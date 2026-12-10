from flask import Blueprint, request, jsonify, current_app
import os
import uuid
import base64
import binascii
from io import BytesIO
from datetime import datetime
from PIL import Image
from sqlalchemy import or_
from .. import db
from ..models.photo import Photo
from ..models.business_operation_log import add_photo_log
from ..models.machine_new import MachineNew as Machine
from ..utils.simple_auth_utils import route_permission
from ..utils.auth_utils import get_user_id_from_token  # 添加这个导入
from ..constants.simple_permission_constants import ROUTE_PHOTO, ROUTE_PHOTO_MANAGE
from ..models.simple_permission import get_user_role_from_token
from ..utils.upload_utils import (
    get_date_dir,
    save_uploaded_file,
    get_processing_queue,
    UPLOAD_CONFIG
)
from ..utils.photo_image_processing import cleanup_created_files, generate_photo_variants, inspect_photo

photo_bp = Blueprint('photo_bp', __name__, url_prefix='/api')


def _photo_paths():
    root = os.path.abspath(os.path.join(current_app.root_path, "..", UPLOAD_CONFIG["IMAGE_UPLOAD_FOLDER"]))
    return root


def _validate_photo_upload(file_storage):
    ext = os.path.splitext(file_storage.filename or "")[1].lower()
    expected_formats = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
    if ext not in expected_formats:
        raise ValueError("仅支持 JPG/JPEG/PNG/WEBP 格式")
    file_storage.stream.seek(0)
    try:
        with Image.open(file_storage.stream) as image:
            image.verify()
        file_storage.stream.seek(0)
        with Image.open(file_storage.stream) as image:
            actual_format = (image.format or "").upper()
    except Exception as exc:
        raise ValueError("图片文件无法解码") from exc
    finally:
        file_storage.stream.seek(0)
    if actual_format != expected_formats[ext]:
        raise ValueError("文件扩展名与实际图片格式不一致")


def _save_batch_photo_source(file_data, photos_root):
    encoded = file_data.get("file_content")
    if not encoded:
        raise ValueError("缺少文件内容")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("图片内容不是有效的 Base64") from exc
    try:
        with Image.open(BytesIO(raw)) as image:
            image.verify()
        with Image.open(BytesIO(raw)) as image:
            image_format = (image.format or "").upper()
    except Exception as exc:
        raise ValueError("图片文件无法解码") from exc
    ext = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(image_format)
    if not ext:
        raise ValueError("仅支持 JPG/JPEG/PNG/WEBP 格式")
    save_dir = get_date_dir(photos_root)
    os.makedirs(save_dir, exist_ok=True)
    path = os.path.join(save_dir, f"{uuid.uuid4().hex}{ext}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
    with os.fdopen(fd, "wb") as output:
        output.write(raw)
    return path


def _delete_source_if_unreferenced(source_path, photos_root):
    if not source_path or not os.path.isfile(source_path):
        return
    rel = os.path.relpath(source_path, photos_root).replace("\\", "/")
    referenced = Photo.query.filter(or_(
        Photo.original_path == rel,
        Photo.normal_path == rel,
        Photo.thumbnail_path == rel,
    )).first()
    if not referenced:
        os.remove(source_path)


def _mark_photo_failed(photo_id):
    try:
        photo = Photo.query.get(photo_id)
        if photo:
            photo.compress_status = "failed"
            db.session.commit()
    except Exception as exc:
        db.session.rollback()
        print(f"照片压缩失败状态更新失败: {exc}")


def _photo_variants_worker(photo_id, source_path, photos_root):
    created_files = []
    database_committed = False
    try:
        photo = Photo.query.get(photo_id)
        if not photo:
            return
        photo.compress_status = "processing"
        db.session.commit()

        result = generate_photo_variants(source_path, photos_root, {"normal", "original"})
        created_files = result["created_files"]
        for relative_path in (result["paths"]["normal"], result["paths"]["original"]):
            with Image.open(os.path.join(photos_root, relative_path)) as image:
                image.verify()

        photo = Photo.query.get(photo_id)
        if not photo:
            cleanup_created_files(created_files)
            return
        photo.normal_path = result["paths"]["normal"]
        photo.original_path = result["paths"]["original"]
        photo.file_size = os.path.getsize(os.path.join(photos_root, photo.original_path))
        photo.compress_status = "success"
        db.session.commit()
        database_committed = True
        try:
            _delete_source_if_unreferenced(source_path, photos_root)
        except OSError as cleanup_error:
            print(f"照片 {photo_id} 已完成登记，源文件清理失败: {cleanup_error}")
    except Exception as exc:
        db.session.rollback()
        if database_committed:
            print(f"照片 {photo_id} 路径已提交；后续清理失败，不回收已登记文件: {exc}")
            return
        cleanup_created_files(created_files)
        _mark_photo_failed(photo_id)
        print(f"照片 {photo_id} 处理失败，保留上传源文件: {exc}")


def _create_photo_record(source_path, title, tags, machine_id, remark, uploader):
    photos_root = _photo_paths()
    info = inspect_photo(source_path)
    is_large = info["max_side"] > 1280
    requested = {"thumbnail"}
    if not is_large:
        requested.update({"normal", "original"})
    prepared = generate_photo_variants(source_path, photos_root, requested)
    paths = prepared["paths"]
    search_field = f"{title} {tags} {remark}"
    if machine_id:
        machine = Machine.query.filter_by(id=machine_id).first()
        if machine:
            search_field += f" {machine.model} {machine.original_model}"
    photo = Photo(
        title=title,
        tags=tags,
        machine_id=machine_id,
        remark=remark,
        search_field=search_field,
        uploader=uploader,
        upload_time=datetime.utcnow(),
        original_path=paths.get("original"),
        thumbnail_path=paths["thumbnail"],
        normal_path=paths.get("normal") or paths["thumbnail"],
        original_width=info["width"],
        original_height=info["height"],
        file_size=os.path.getsize(source_path),
        compress_status="pending" if is_large else "success",
    )
    try:
        db.session.add(photo)
        db.session.commit()
    except Exception:
        db.session.rollback()
        cleanup_created_files(prepared["created_files"])
        raise

    if is_large:
        try:
            get_processing_queue().add_task(
                task_type="photo_variants",
                handler_func=_photo_variants_worker,
                photo_id=photo.id,
                source_path=source_path,
                photos_root=photos_root,
            )
        except Exception:
            _mark_photo_failed(photo.id)
            # Thumbnail and source remain valid, so keep the upload successful.
    else:
        try:
            _delete_source_if_unreferenced(source_path, photos_root)
        except Exception as cleanup_error:
            print(f"照片 {photo.id} 已完成登记，源文件清理失败: {cleanup_error}")
    return photo, prepared

# 全局变量来存储应用实例
app_instance = None

def set_app_instance(app):
    global app_instance
    app_instance = app
    # 初始化处理队列
    from ..utils.upload_utils import get_processing_queue
    processing_queue = get_processing_queue()
    processing_queue.set_app_instance(app)

@photo_bp.route('/photos', methods=['GET'])
@route_permission(ROUTE_PHOTO)
def get_photos():
    """获取照片列表（正常照片，不包括已删除的）"""
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 10, type=int)
        search = request.args.get('search', '')
        # 获取machine_id参数
        machine_id_raw = request.args.get('machine_id')

        # 只有在machine_id_raw不为空字符串且不为None时才处理
        if machine_id_raw is not None and machine_id_raw != '':
            try:
                # 尝试将传入的值作为整数处理
                machine_id = int(machine_id_raw)
                # 如果传入的是整数，直接使用
            except (ValueError, TypeError):
                # 如果无法转换为整数，假定是型号，查找机器
                machine = Machine.query.filter_by(id=machine_id_raw).first()
                if machine:
                    # 如果机器存在，使用其型号
                    machine_id = machine.model
                else:
                    # 如果型号不存在，使用特殊值确保返回空结果
                    machine_id = -1  # 使用特殊标记
        else:
            # 如果没有提供machine_id参数，设为None
            machine_id = None

        # 使用通用函数检查用户权限
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        # 使用模型的分页方法获取正常照片（is_deleted=0）
        pagination = Photo.get_paginated_photos(
            page=page,
            per_page=per_page,
            search=search,
            machine_id=machine_id,
            is_admin=is_admin,
            uploader=user_role,
            is_deleted=0  # 获取正常照片
        )

        photos = pagination.items

        # 根据用户权限处理数据
        photos_data = []
        for photo in photos:
            photo_dict = photo.to_dict()
            if not is_admin:
                # 非管理员用户不显示某些字段（如果需要）
                pass
            photos_data.append(photo_dict)

        return jsonify({
            'success': True,
            'data': {
                'photos': photos_data,
                'total': pagination.total,
                'pages': pagination.pages,
                'current_page': page
            }
        })
    except Exception as e:
        print(f"获取照片列表失败: {str(e)}")  # 使用print替代current_app.logger
        return jsonify({'success': False, 'message': str(e)}), 500

@photo_bp.route('/photos/batch-upload', methods=['POST'])
@route_permission(ROUTE_PHOTO)
def batch_upload_photos():
    """Batch photos use the same processing pipeline as single uploads."""
    try:
        # 获取JSON数据
        data = request.get_json()
        if not data or 'files_data' not in data:
            return jsonify({'success': False, 'message': '未提供批量上传数据'}), 400

        files_data = data['files_data']
        if not isinstance(files_data, list):
            return jsonify({'success': False, 'message': 'files_data必须是数组'}), 400

        results = []
        photos_root = _photo_paths()
        for file_data in files_data:
            source_path = None
            try:
                title = file_data.get('title', '')
                tags = file_data.get('tags', '')
                raw_machine_id = file_data.get('machine_id')
                machine_id = int(raw_machine_id) if str(raw_machine_id or '').isdigit() else None
                remark = file_data.get('remark', '')
                user_role = get_user_role_from_token()
                uploader = file_data.get('uploader', user_role or 'system')
                source_path = _save_batch_photo_source(file_data, photos_root)
                photo, process_result = _create_photo_record(
                    source_path, title, tags, machine_id, remark, uploader
                )

                # 记录照片创建日志
                try:
                    user_id = get_user_id_from_token()
                    # 如果无法获取用户ID，使用默认值
                    if not user_id:
                        user_id = 'system'  # 使用默认操作员ID
                    add_photo_log(
                        photo_id=photo.id,
                        operation_type='create',
                        operator_id=user_id,
                        details={
                            "action": "create",
                            "user": user_role,
                            "photo_data": {
                                "title": title,
                                "tags": tags,
                                "machine_id": machine_id,
                                "remark": remark,
                                "file_size": photo.file_size,
                                "original_path": photo.original_path,
                                "thumbnail_path": photo.thumbnail_path
                            }
                        }
                    )
                except Exception as log_error:
                    print(f"记录照片创建日志失败: {str(log_error)}")

                results.append({
                    'success': True,
                    'message': '上传成功',
                    'photo_id': photo.id,
                    'title': title
                })

            except Exception as e:
                db.session.rollback()
                results.append({
                    'success': False,
                    'message': f'上传失败: {str(e)}',
                    'title': file_data.get('title', '未知文件')
                })

        return jsonify({
            'success': True,
            'message': f'批量上传完成',
            'results': results
        })

    except Exception as e:
        print(f"批量上传照片失败: {str(e)}")
        return jsonify({'success': False, 'message': f'批量上传失败：{str(e)}'}), 500


@photo_bp.route('/photos', methods=['POST'])
@route_permission(ROUTE_PHOTO)
def upload_photo():
    """图片上传接口：先入库返回，后台异步压缩"""
    try:
        if 'file' not in request.files:
            return jsonify({'success': False, 'message': '未提供文件'}), 400

        file = request.files['file']
        if file.filename == '':
            return jsonify({'success': False, 'message': '未选择文件'}), 400

        # 获取当前用户信息，作为上传者
        user_role = get_user_role_from_token()
        uploader = request.form.get('uploader', user_role or 'system')  # 优先使用从前端传来的上传者信息，如果获取不到则使用当前用户或system

        # 获取其他字段
        title = request.form.get('title', '')
        tags = request.form.get('tags', '')
        machine_id = request.form.get('machine_id', type=int)
        remark = request.form.get('remark', '')
        print(f'Uploader: {uploader}, Title: {title}, Tags: {tags}, Machine ID: {machine_id}, Remark: {remark}')

        try:
            _validate_photo_upload(file)
        except ValueError as exc:
            return jsonify({'success': False, 'message': str(exc)}), 400

        photos_root = _photo_paths()
        source_path, _, _ = save_uploaded_file(file, photos_root)
        photo, process_result = _create_photo_record(
            source_path, title, tags, machine_id, remark, uploader
        )

        # 记录照片创建日志
        try:
            user_id = get_user_id_from_token()
            # 如果无法获取用户ID，使用默认值
            if not user_id:
                user_id = 'system'  # 使用默认操作员ID
            add_photo_log(
                photo_id=photo.id,
                operation_type='create',
                operator_id=user_id,
                details={
                    "action": "create",
                    "user": user_role,
                    "photo_data": {
                        "title": title,
                        "tags": tags,
                        "machine_id": machine_id,
                        "remark": remark,
                        "file_size": photo.file_size,
                        "original_path": photo.original_path,
                        "thumbnail_path": photo.thumbnail_path
                    }
                }
            )
        except Exception as log_error:
            print(f"记录照片创建日志失败: {str(log_error)}")

        # 返回成功响应
        return jsonify({
            'success': True,
            'message': '上传成功',
            'data': {
                'id': photo.id,
                'title': photo.title,
                'normal_path': photo.normal_path,
                'thumbnail_path': photo.thumbnail_path,
                'compress_status': photo.compress_status
            }
        }), 200
    except Exception as e:
        print(f"上传图片失败: {str(e)}")  # 使用print替代current_app.logger
        return jsonify({'success': False, 'message': f'上传失败：{str(e)}'}), 500

@photo_bp.route('/photos/<int:photo_id>', methods=['GET'])
@route_permission(ROUTE_PHOTO_MANAGE)
def get_photo(photo_id):
    """获取单个照片信息"""
    try:
        # 使用通用函数检查用户权限
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        photo = Photo.query.get(photo_id)
        if not photo:
            return jsonify({'success': False, 'message': '照片不存在'}), 404

        # 移除权限限制，允许所有用户查看照片
        photo_dict = photo.to_dict()

        return jsonify({
            'success': True,
            'data': photo_dict
        })
    except Exception as e:
        print(f"获取照片信息失败: {str(e)}")  # 使用print替代current_app.logger
        return jsonify({'success': False, 'message': str(e)}), 500

@photo_bp.route('/photos/<int:photo_id>', methods=['PUT'])
@route_permission(ROUTE_PHOTO)
def update_photo(photo_id):
    """更新照片信息"""
    try:
        photo = Photo.query.get(photo_id)
        if not photo:
            return jsonify({'success': False, 'message': '照片不存在'}), 404

        # 获取当前用户信息
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        # 移除普通用户的权限限制，允许所有用户更新照片
        # 如果需要保留权限控制，可以在这里添加特定逻辑

        data = request.get_json()

        # 记录更新前的数据
        old_data = {
            "title": photo.title,
            "tags": photo.tags,
            "machine_id": photo.machine_id,
            "remark": photo.remark
        }

        # 更新字段
        updated_fields = {}
        if 'title' in data and photo.title != data['title']:
            updated_fields['title'] = {"old": photo.title, "new": data['title']}
            photo.title = data['title']
        if 'tags' in data and photo.tags != data['tags']:
            updated_fields['tags'] = {"old": photo.tags, "new": data['tags']}
            photo.tags = data['tags']
        if 'machine_id' in data and photo.machine_id != data['machine_id']:
            updated_fields['machine_id'] = {"old": photo.machine_id, "new": data['machine_id']}
            photo.machine_id = data['machine_id']
        if 'remark' in data and photo.remark != data['remark']:
            updated_fields['remark'] = {"old": photo.remark, "new": data['remark']}
            photo.remark = data['remark']

        # 重新构建搜索字段
        search_field = f"{photo.title} {photo.tags} {photo.remark}"
        if photo.machine_id:
            machine = Machine.query.filter_by(model=photo.machine_id).first()
            if machine:
                search_field += f" {machine.model} {machine.original_model}"
        photo.search_field = search_field

        db.session.commit()

        # 如果有字段被更新，则记录日志
        if updated_fields:
            try:
                user_id = get_user_id_from_token()
                # 如果无法获取用户ID，使用默认值
                if not user_id:
                    user_id = 'system'  # 使用默认操作员ID
                add_photo_log(
                    photo_id=photo.id,
                    operation_type='update',
                    operator_id=user_id,
                    details={
                        "action": "update",
                        "user": user_role,
                        "updated_fields": updated_fields,
                        "photo_data": {
                            "id": photo.id,
                            "title": photo.title,
                            "tags": photo.tags,
                            "machine_id": photo.machine_id,
                            "remark": photo.remark
                        }
                    }
                )
            except Exception as log_error:
                print(f"记录照片更新日志失败: {str(log_error)}")

        return jsonify({
            'success': True,
            'message': '照片更新成功',
            'data': photo.to_dict()
        })
    except Exception as e:
        db.session.rollback()
        print(f"更新照片失败: {str(e)}")  # 使用print替代current_app.logger
        return jsonify({'success': False, 'message': str(e)}), 500

@photo_bp.route('/photos/<int:photo_id>', methods=['DELETE'])
@route_permission(ROUTE_PHOTO)
def delete_photo(photo_id):
    """逻辑删除照片（放入回收站）"""
    try:
        photo = Photo.query.get(photo_id)
        if not photo:
            return jsonify({'success': False, 'message': '照片不存在'}), 404

        # 获取当前用户信息
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        # 记录删除前的详细信息
        photo_data = {
            "id": photo.id,
            "title": photo.title,
            "tags": photo.tags,
            "machine_id": photo.machine_id,
            "remark": photo.remark,
            "thumbnail_path": photo.thumbnail_path,
            "normal_path": photo.normal_path,
            "original_path": photo.original_path,
            "file_size": photo.file_size,
            "uploader": photo.uploader,
            "upload_time": photo.upload_time.isoformat() if photo.upload_time else None
        }

        # 设置逻辑删除标记及相关信息，不删除物理文件
        photo.is_deleted = 1
        photo.delete_time = datetime.now()  # 记录删除时间
        photo.delete_operator = user_role or 'system'  # 记录删除操作人
        db.session.commit()

        # 记录照片删除日志
        try:
            user_id = get_user_id_from_token()
            # 如果无法获取用户ID，使用默认值
            if not user_id:
                user_id = 'system'  # 使用默认操作员ID
            add_photo_log(
                photo_id=photo.id,
                operation_type='delete',
                operator_id=user_id,
                details={
                    "action": "delete",
                    "user": user_role,
                    "photo_data": photo_data
                }
            )
        except Exception as log_error:
            print(f"记录照片删除日志失败: {str(log_error)}")

        return jsonify({
            'success': True,
            'message': '照片已移至回收站'
        })
    except Exception as e:
        db.session.rollback()
        print(f"删除照片失败: {str(e)}")  # 使用print替代current_app.logger
        return jsonify({'success': False, 'message': str(e)}), 500


@photo_bp.route('/photos/recycle-bin', methods=['GET'])
@route_permission(ROUTE_PHOTO_MANAGE)  # 需要管理权限才能访问回收站
def get_deleted_photos():
    """获取已删除的照片列表（回收站）"""
    try:
        # 检查用户权限
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 10, type=int)
        search = request.args.get('search', '')
        # 获取machine_id参数
        machine_id_raw = request.args.get('machine_id')

        # 处理machine_id参数
        machine_id = None
        if machine_id_raw is not None and machine_id_raw != '':
            try:
                machine_id = int(machine_id_raw)
            except (ValueError, TypeError):
                machine = Machine.query.filter_by(model=machine_id_raw).first()
                if machine:
                    machine_id = machine.model
                else:
                    machine_id = -1  # 特殊标记

        # 使用模型的分页方法获取已删除照片（is_deleted=1）
        pagination = Photo.get_paginated_photos(
            page=page,
            per_page=per_page,
            search=search,
            machine_id=machine_id,
            is_admin=is_admin,
            uploader=user_role,
            is_deleted=1  # 获取已删除照片
        )

        photos = pagination.items

        # 根据用户权限处理数据
        photos_data = []
        for photo in photos:
            photo_dict = photo.to_dict()
            if not is_admin:
                # 非管理员用户不显示某些字段（如果需要）
                pass
            photos_data.append(photo_dict)

        return jsonify({
            'success': True,
            'data': {
                'photos': photos_data,
                'total': pagination.total,
                'pages': pagination.pages,
                'current_page': page
            }
        })
    except Exception as e:
        print(f"获取回收站照片列表失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500


@photo_bp.route('/photos/recycle-bin/<int:photo_id>/restore', methods=['PUT'])
@route_permission(ROUTE_PHOTO_MANAGE)  # 需要管理权限才能恢复
def restore_photo(photo_id):
    """从回收站恢复照片"""
    try:
        # 获取当前用户信息
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        # 查询已删除的照片
        photo = Photo.query.filter_by(id=photo_id, is_deleted=1).first()
        if not photo:
            return jsonify({'success': False, 'message': '照片不存在或不在回收站中'}), 404

        # 恢复照片
        photo.is_deleted = 0
        photo.delete_time = None
        photo.delete_operator = None
        db.session.commit()

        # 记录恢复日志
        try:
            user_id = get_user_id_from_token()
            # 如果无法获取用户ID，使用默认值
            if not user_id:
                user_id = 'system'  # 使用默认操作员ID
            add_photo_log(
                photo_id=photo.id,
                operation_type='restore',
                operator_id=user_id,
                details={
                    "action": "restore",
                    "user": user_role,
                    "photo_data": photo.to_dict()
                }
            )
        except Exception as log_error:
            print(f"记录照片恢复日志失败: {str(log_error)}")

        return jsonify({
            'success': True,
            'message': '照片恢复成功'
        })
    except Exception as e:
        db.session.rollback()
        print(f"恢复照片失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500


@photo_bp.route('/photos/permanent-delete', methods=['DELETE'])
@route_permission(ROUTE_PHOTO_MANAGE)  # 需要管理权限才能永久删除
def permanent_delete_photos():
    """物理删除照片，去重并保留仍被其他照片记录引用的文件。"""
    try:
        user_role = get_user_role_from_token()
        data = request.get_json() or {}
        photo_ids = data.get('photo_ids', [])
        if not photo_ids:
            return jsonify({'success': False, 'message': '未选择要删除的照片'}), 400

        photos = Photo.query.filter(Photo.id.in_(photo_ids), Photo.is_deleted == 1).all()
        if len(photos) != len(photo_ids):
            return jsonify({'success': False, 'message': '部分照片不存在或不在回收站中'}), 400

        candidate_paths = set()
        photo_details_for_logs = {}
        for photo in photos:
            photo_details_for_logs[photo.id] = {
                "id": photo.id,
                "title": photo.title,
                "tags": photo.tags,
                "machine_id": photo.machine_id,
                "remark": photo.remark,
                "thumbnail_path": photo.thumbnail_path,
                "normal_path": photo.normal_path,
                "original_path": photo.original_path,
            }
            candidate_paths.update(path for path in (
                photo.thumbnail_path, photo.normal_path, photo.original_path
            ) if path)
            db.session.delete(photo)
            try:
                add_photo_log(
                    photo_id=photo.id,
                    operation_type='physical_delete',
                    operator_id=get_user_id_from_token() or 'system',
                    details={
                        "action": "physical_delete",
                        "user": user_role,
                        "photo_data": photo_details_for_logs[photo.id],
                    },
                )
            except Exception as log_error:
                print(f"记录照片物理删除日志失败: {str(log_error)}")

        db.session.commit()

        # The DB commit comes first. Remove each unique file only when no
        # remaining photo row (including recycle-bin rows) references it.
        photos_root = os.path.realpath(_photo_paths())
        removed_files = 0
        for relative_path in candidate_paths:
            still_referenced = Photo.query.filter(or_(
                Photo.original_path == relative_path,
                Photo.normal_path == relative_path,
                Photo.thumbnail_path == relative_path,
            )).first()
            if still_referenced:
                continue
            full_path = os.path.realpath(os.path.join(photos_root, relative_path))
            if os.path.commonpath([photos_root, full_path]) != photos_root:
                print(f"跳过照片目录外路径: {relative_path}")
                continue
            if os.path.isfile(full_path):
                try:
                    os.remove(full_path)
                    removed_files += 1
                except OSError as file_error:
                    print(f"清理照片文件失败 {relative_path}: {file_error}")

        return jsonify({
            'success': True,
            'message': f'成功永久删除 {len(photos)} 张照片，清理 {removed_files} 个未被引用的文件'
        })
    except Exception as e:
        db.session.rollback()
        print(f"永久删除照片失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@photo_bp.route('/photos/machines', methods=['GET'])
@route_permission(ROUTE_PHOTO_MANAGE)
def get_machines_for_photos():
    """获取机器列表（用于照片关联）"""
    try:
        # 获取所有未删除的机器
        machines = Machine.query.filter_by(is_deleted=0).all()

        machine_list = []
        for machine in machines:
            machine_list.append({
                'id': machine.id,
                'model': machine.model,
                'original_model': machine.original_model
            })

        return jsonify({
            'success': True,
            'data': machine_list
        })
    except Exception as e:
        print(f"获取机器列表失败: {str(e)}")  # 使用print替代current_app.logger
        return jsonify({'success': False, 'message': str(e)}), 500
