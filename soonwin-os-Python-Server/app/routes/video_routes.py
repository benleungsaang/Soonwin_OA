from flask import Blueprint, request, jsonify, current_app
from werkzeug.exceptions import RequestEntityTooLarge
import os
import uuid
import shutil
from datetime import datetime
from .. import db
from ..models.video import Video
from ..models.business_operation_log import add_video_log
from ..models.simple_permission import get_user_role_from_token
from ..utils.simple_auth_utils import route_permission
from ..models.machine_new import MachineNew as Machine
from ..constants.simple_permission_constants import ROUTE_VIDEO, ROUTE_VIDEO_MANAGE
from ..utils.upload_utils import (
    validate_file_type,
    save_uploaded_file,
    process_video_with_variants,
    add_video_compress_task,
    UPLOAD_CONFIG,
    generate_title_based_filename
)
from ..utils.auth_utils import get_user_id_from_token
from ..utils.video_compressor import TARGET_BYTES

video_bp = Blueprint('video_bp', __name__, url_prefix='/api')

def update_video_process_result_wrapper(video_id, status, paths=None, error_msg=None):
    """包装函数，用于更新视频处理结果，适配新的处理队列系统"""
    try:
        if status == "success" and paths:
            update_video_process_result(video_id, paths, status)
        elif status == "processing":
            update_video_process_status(video_id, status)
        elif status == "failed":
            update_video_process_status(video_id, status, error_msg)
    except Exception as e:
        print(f"更新视频处理结果失败: {str(e)}")

def update_video_process_status(video_id, status, error_msg=None, app_context=None):

    """更新视频处理状态"""

    try:

        # 使用提供的应用上下文或创建新的上下文

        if app_context:

            with app_context:

                video = Video.query.get(video_id)

                if video:

                    video.compress_status = status

                    if error_msg:

                        video.remark = f"{video.remark or ''} | 处理错误: {error_msg}" if video.remark else f"处理错误: {error_msg}"

                    db.session.commit()

        else:

            # 直接操作数据库

            video = Video.query.get(video_id)

            if video:

                video.compress_status = status

                if error_msg:

                    video.remark = f"{video.remark or ''} | 处理错误: {error_msg}" if video.remark else f"处理错误: {error_msg}"

                db.session.commit()

    except Exception as e:

        print(f"更新视频处理状态失败: {str(e)}")

def _deprecated_update_video_after_compress(video_id, compressed_path, original_file_path):

    """压缩完成后更新视频记录，但保留原始文件作为备份"""

    from extensions import db

    from ..models.video import Video

    import os



    try:

        video = Video.query.get(video_id)

        if video:

            # 获取压缩后的视频信息

            compressed_size = os.path.getsize(compressed_path)

            video_info = get_video_info(compressed_path)



            # 保存压缩后文件的相对路径到compressed_path字段
            # 使用与视频上传时相同的基础路径计算方法
            video.compressed_path = os.path.relpath(compressed_path, UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER']).replace('\\', '/')

            video.file_size = compressed_size  # 更新为压缩后文件大小

            if video_info:

                video.actual_width = video_info.get('width', 0)

                video.actual_height = video_info.get('height', 0)

                video.duration = video_info.get('fps', 0)  # 暂时用fps字段存储帧率信息



            # 设置压缩状态为完成

            video.compress_status = 'success'



            # 保存更改

            db.session.commit()



            print(f"视频 {video_id} 压缩完成，已更新相关信息")



    except Exception as e:

        print(f"更新视频记录失败: {str(e)}")

def update_video_process_result(video_id, paths, status, duration=None):
    """更新视频处理后的路径"""
    try:
        video = Video.query.get(video_id)
        if not video:
            return

        if paths.get("thumbnail"):
            video.thumbnail_path = paths["thumbnail"]

        # 暂时保留压缩路径字段，但不设置实际压缩功能
        # if paths.get("compressed"):
        #     video.compressed_path = paths["compressed"]

        video.compress_status = status

        # 如果有新的缩略图，更新文件大小和尺寸信息
        if paths.get("thumbnail"):
            thumbnail_path = os.path.join(".", "assets","Media", "Videos", paths["thumbnail"])
            if os.path.exists(thumbnail_path):
                # 更新视频尺寸（从缩略图获取，实际应从视频获取）
                from PIL import Image
                img = Image.open(thumbnail_path)
                video.original_width, video.original_height = img.size

        # 如果提供了时长信息
        if duration:
            video.duration = duration

        db.session.commit()
    except Exception as e:
        print(f"更新视频处理结果失败: {str(e)}")

def update_video_after_compress(video_id, result):
    """Persist a validated compressor result before any source-file deletion."""
    try:
        video = Video.query.get(video_id)
        if not video:
            return False

        action = result.get("action")
        if action == "original":
            if video.compressed_path:
                video.original_path = video.compressed_path
            video.compressed_path = None
            video.file_size = result["source_bytes"]
            current_thumbnail = os.path.join(
                UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER'], video.thumbnail_path or ''
            )
            if not os.path.isfile(current_thumbnail):
                source_path = result.get('source')
                if source_path and os.path.isfile(source_path):
                    prefix = os.path.splitext(os.path.basename(source_path))[0]
                    ext = os.path.splitext(source_path)[1].lstrip('.')
                    thumbnail_result = process_video_with_variants(
                        source_path,
                        UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER'],
                        prefix,
                        ext,
                    )
                    thumbnail_path = thumbnail_result['paths'].get('thumbnail', '')
                    if thumbnail_path:
                        video.thumbnail_path = thumbnail_path
        elif action == "watermarked":
            output_path = result.get("output")
            if not output_path or not os.path.isfile(output_path):
                return False

            output_prefix = os.path.splitext(os.path.basename(output_path))[0]
            output_ext = os.path.splitext(output_path)[1].lstrip('.')
            thumbnail_result = process_video_with_variants(
                output_path,
                UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER'],
                output_prefix,
                output_ext,
            )
            thumbnail_path = thumbnail_result['paths'].get('thumbnail', '')
            if not thumbnail_path:
                raise RuntimeError('watermarked video thumbnail regeneration failed')

            video.original_path = os.path.relpath(
                output_path, UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER']
            ).replace('\\', '/')
            video.compressed_path = None
            video.thumbnail_path = thumbnail_path
            video.file_size = result["output_bytes"]
        elif action in ("compressed", "cached"):
            output_path = result.get("output")
            if not output_path or not os.path.isfile(output_path):
                return False

            output_prefix = os.path.splitext(os.path.basename(output_path))[0]
            output_ext = os.path.splitext(output_path)[1].lstrip('.')
            thumbnail_result = process_video_with_variants(
                output_path,
                UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER'],
                output_prefix,
                output_ext,
            )
            thumbnail_path = thumbnail_result['paths'].get('thumbnail', '')
            if not thumbnail_path:
                raise RuntimeError('final video thumbnail regeneration failed')

            video.compressed_path = os.path.relpath(
                output_path, UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER']
            ).replace('\\', '/')
            video.thumbnail_path = thumbnail_path
            video.file_size = result["output_bytes"]
        else:
            return False

        video.compress_status = "success"
        db.session.commit()
        return True
    except Exception as error:
        db.session.rollback()
        print(f"更新视频压缩结果失败: {error}")
        return False

def process_video(original_file, base_save_dir="./assets/Media/Videos", title=""):
    """
    处理上传视频，生成缩略图等
    :param original_file: Flask上传的File对象
    :param base_save_dir: 基础存储目录
    :param title: 视频标题，用于生成文件名
    :return: 视频路径、缩略图路径等信息
    """
    # 生成自定义文件名，如果提供了标题
    custom_filename = None
    if title:
        custom_filename = generate_title_based_filename(title, original_file.filename)

    # 保存原视频
    original_save_path, relative_path, unique_filename = save_uploaded_file(original_file, base_save_dir, custom_filename=custom_filename)

    # 获取文件信息
    ext = unique_filename.split('.')[-1].lower()
    file_prefix = unique_filename.rsplit('.', 1)[0]

    # 生成视频缩略图（立即生成，但不进行视频压缩）
    result = process_video_with_variants(original_save_path, base_save_dir, file_prefix, ext)

    # 获取视频基本信息
    file_size = os.path.getsize(original_save_path)

    return {
        "paths": {
            "thumbnail": result['paths'].get('thumbnail', ''),
            "original": relative_path,
            "compressed": ""
        },
        "file_size": file_size,
        "duration": result.get('duration', 0.0),
        "original_width": result.get('width', 0),
        "original_height": result.get('height', 0),
        "need_processing": result['needs_processing'],
        "original_file_path": original_save_path,  # 原视频物理路径
        "file_prefix": file_prefix,
        "ext": ext,
        "save_dir": os.path.dirname(original_save_path),
        "base_save_dir": base_save_dir
    }

@video_bp.route('/videos', methods=['GET'])
@route_permission(ROUTE_VIDEO)
def get_videos():
    """获取视频列表"""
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
                machine = Machine.query.filter_by(model=machine_id_raw).first()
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

        # 构建查询
        pagination = Video.get_paginated_videos(
            page=page,
            per_page=per_page,
            search=search,
            machine_id=machine_id,
            is_admin=is_admin,
            uploader=None  # 移除权限限制，所有用户都能看到所有视频
        )

        videos = pagination.items

        # 根据用户权限处理数据
        videos_data = []
        for video in videos:
            video_dict = video.to_dict()
            if not is_admin:
                # 非管理员用户不显示某些字段（如果需要）
                pass
            videos_data.append(video_dict)

        return jsonify({
            'success': True,
            'data': {
                'videos': videos_data,
                'total': pagination.total,
                'pages': pagination.pages,
                'current_page': page
            }
        })
    except Exception as e:
        print(f"获取视频列表失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@video_bp.route('/videos', methods=['POST'])
@route_permission(ROUTE_VIDEO)
def upload_video():
    """Save, commit, then asynchronously prepare every newly uploaded video."""
    # This endpoint accepts large video uploads. Keep the global Flask request
    # limit for other endpoints, then enforce the uncompressed file limit below.
    request.max_content_length = 1024 * 1024 * 1024
    process_result = None
    committed = False
    try:
        if 'file' not in request.files:
            return jsonify({'success': False, 'message': '未提供文件'}), 400

        file = request.files['file']
        if file.filename == '':
            return jsonify({'success': False, 'message': '未选择文件'}), 400

        # 获取当前用户信息，作为上传者
        user_role = get_user_role_from_token()
        uploader = request.form.get('uploader', user_role or 'system')

        # 获取其他字段
        title = request.form.get('title', '')
        tags = request.form.get('tags', '')
        machine_id = request.form.get('machine_id', '')  # 机器ID是型号字符串，不是整数
        remark = request.form.get('remark', '')
        watermark_enabled = request.form.get('watermark_enabled', 'false').strip().lower() in {
            'true', '1', 'yes', 'on'
        }
        compress_enabled = request.form.get('compress_video', 'true').strip().lower() in {
            'true', '1', 'yes', 'on'
        }
        if not compress_enabled:
            file.stream.seek(0, os.SEEK_END)
            file_size = file.stream.tell()
            file.stream.seek(0)
            if file_size > 500 * 1024 * 1024:
                return jsonify({'success': False, 'message': '未启用压缩时，视频大小不能超过500MB'}), 413
        watermark_position_raw = request.form.get('watermark_position', '2')
        try:
            watermark_position = int(watermark_position_raw)
        except (TypeError, ValueError):
            return jsonify({'success': False, 'message': '水印位置无效'}), 400
        if watermark_position not in {1, 2, 3, 4, 5}:
            return jsonify({'success': False, 'message': '水印位置必须为1到5'}), 400
        print(
            f'Uploader: {uploader}, Title: {title}, Tags: {tags}, '
            f'Machine ID: {machine_id}, Remark: {remark}, '
            f'Watermark: {watermark_enabled}, Compression: {compress_enabled}, '
            f'Position: {watermark_position}'
        )

        # 验证视频文件
        is_valid, msg = validate_file_type(file, UPLOAD_CONFIG['VIDEO_ALLOWED_EXTENSIONS'])
        if not is_valid:
            return jsonify({'success': False, 'message': msg}), 400

        # 处理视频
        process_result = process_video(file, UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER'], title=title)

        # 构建搜索字段
        search_field = f"{title} {tags} {remark}"
        if machine_id:  # 检查machine_id是否不为空字符串
            machine = Machine.query.filter_by(id=machine_id).first()
            if machine:
                search_field += f" {machine.model} {machine.original_model}"

        # 创建视频记录
        video = Video(
            title=title,
            tags=tags,
            machine_id=machine_id,
            remark=remark,
            search_field=search_field,
            uploader=uploader,
            original_path=process_result["paths"]["original"],
            thumbnail_path=process_result["paths"]["thumbnail"],
            compressed_path=process_result["paths"]["compressed"] if process_result["paths"]["compressed"] else None,
            original_width=process_result["original_width"],
            original_height=process_result["original_height"],
            duration=process_result["duration"],
            file_size=process_result["file_size"],
            compress_status=(
                "pending"
                if watermark_enabled or compress_enabled
                else "success"
            )
        )

        db.session.add(video)
        db.session.commit()
        committed = True

        # 记录视频创建日志
        try:
            user_id = get_user_id_from_token()
            add_video_log(
                video_id=video.id,
                operation_type='create',
                operator_id=user_id,
                details={
                    "action": "create",
                    "user": user_role,
                    "video_data": {
                        "title": title,
                        "tags": tags,
                        "machine_id": machine_id,
                        "remark": remark,
                        "file_size": process_result["file_size"],
                        "original_path": process_result["paths"]["original"],
                        "thumbnail_path": process_result["paths"]["thumbnail"]
                    }
                }
            )
        except Exception as log_error:
            print(f"记录视频创建日志失败: {str(log_error)}")

        # Only tasks that can change the video enter the async lifecycle.
        needs_background_processing = (
            watermark_enabled or compress_enabled
        )
        if needs_background_processing:
            try:
                add_video_compress_task(
                    video_id=video.id,
                    original_file_path=process_result["original_file_path"],
                    base_save_dir=process_result["base_save_dir"],
                    app_instance=app_instance,
                    watermark_enabled=watermark_enabled,
                    watermark_position=watermark_position,
                    compress_enabled=compress_enabled,
                )
            except Exception as enqueue_error:
                update_video_process_status(video.id, 'failed', str(enqueue_error))
                raise

        # 返回成功响应
        return jsonify({
            'success': True,
            'message': '上传成功',
            'data': {
                'id': video.id,
                'title': video.title,
                'original_path': video.original_path,
                'thumbnail_path': video.thumbnail_path,
                'compress_status': video.compress_status
            }
        }), 200
    except RequestEntityTooLarge as e:
        if not committed:
            db.session.rollback()
        print(f'视频上传请求体超过限制: {str(e)}')
        return jsonify({'success': False, 'message': '上传请求体超过允许大小'}), 413
    except Exception as e:
        if not committed:
            db.session.rollback()
            if process_result:
                for path in (
                    process_result.get("original_file_path"),
                    os.path.join(
                        UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER'],
                        process_result["paths"].get("thumbnail", ""),
                    ) if process_result["paths"].get("thumbnail") else None,
                ):
                    if path and os.path.isfile(path):
                        try:
                            os.remove(path)
                        except OSError as cleanup_error:
                            print(f"上传失败后的文件清理失败: {cleanup_error}")
        print(f"上传视频失败: {str(e)}")
        return jsonify({'success': False, 'message': f'上传失败：{str(e)}'}), 500

@video_bp.route('/videos/<int:video_id>', methods=['GET'])
@route_permission(ROUTE_VIDEO)
def get_video(video_id):
    """获取单个视频信息"""
    try:
        # 使用通用函数检查用户权限
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        video = Video.get_video_by_id(video_id, is_admin, None)  # 移除权限限制
        if not video:
            return jsonify({'success': False, 'message': '视频不存在'}), 404

        return jsonify({
            'success': True,
            'data': video.to_dict()
        })
    except Exception as e:
        print(f"获取视频信息失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@video_bp.route('/videos/<int:video_id>', methods=['PUT'])
@route_permission(ROUTE_VIDEO)
def update_video(video_id):
    """更新视频信息"""
    try:
        video = Video.query.get(video_id)
        if not video:
            return jsonify({'success': False, 'message': '视频不存在'}), 404

        # 获取当前用户信息
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        # 记录更新前的数据
        old_data = {
            "title": video.title,
            "tags": video.tags,
            "machine_id": video.machine_id,
            "remark": video.remark
        }

        data = request.get_json()

        # 更新字段
        updated_fields = {}
        if 'title' in data and video.title != data['title']:
            updated_fields['title'] = {"old": video.title, "new": data['title']}
            video.title = data['title']
        if 'tags' in data and video.tags != data['tags']:
            updated_fields['tags'] = {"old": video.tags, "new": data['tags']}
            video.tags = data['tags']
        if 'machine_id' in data and video.machine_id != data['machine_id']:
            updated_fields['machine_id'] = {"old": video.machine_id, "new": data['machine_id']}
            video.machine_id = data['machine_id']
        if 'remark' in data and video.remark != data['remark']:
            updated_fields['remark'] = {"old": video.remark, "new": data['remark']}
            video.remark = data['remark']

        # 重新构建搜索字段
        search_field = f"{video.title} {video.tags} {video.remark}"
        if video.machine_id:
            machine = Machine.query.filter_by(model=video.machine_id).first()
            if machine:
                search_field += f" {machine.model} {machine.original_model}"
        video.search_field = search_field

        db.session.commit()

        # 如果有字段被更新，则记录日志
        if updated_fields:
            try:
                user_id = get_user_id_from_token()
                add_video_log(
                    video_id=video.id,
                    operation_type='update',
                    operator_id=user_id,
                    details={
                        "action": "update",
                        "user": user_role,
                        "updated_fields": updated_fields,
                        "video_data": {
                            "id": video.id,
                            "title": video.title,
                            "tags": video.tags,
                            "machine_id": video.machine_id,
                            "remark": video.remark
                        }
                    }
                )
            except Exception as log_error:
                print(f"记录视频更新日志失败: {str(log_error)}")

        return jsonify({
            'success': True,
            'message': '视频更新成功',
            'data': video.to_dict()
        })
    except Exception as e:
        db.session.rollback()
        print(f"更新视频失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@video_bp.route('/videos/<int:video_id>/compress', methods=['POST'])
@route_permission(ROUTE_VIDEO_MANAGE)
def manually_compress_video(video_id):
    """Queue a repeat compression/watermark operation for a video card."""
    try:
        if get_user_role_from_token() != 'admin':
            return jsonify({'success': False, 'message': '仅管理员可以处理视频'}), 403

        video = Video.query.get(video_id)
        if not video or video.is_deleted:
            return jsonify({'success': False, 'message': '视频不存在'}), 404
        if video.compress_status in ('pending', 'processing', 'compressing'):
            return jsonify({'success': False, 'message': '视频正在处理中'}), 400

        options = request.get_json(silent=True) or {}
        mode = options.get('mode', 'overwrite')
        if mode not in {'overwrite', 'save_as'}:
            return jsonify({'success': False, 'message': '处理保存方式无效'}), 400
        compress_enabled = options.get('compress_video', True) is True
        watermark_enabled = options.get('watermark_enabled', False) is True
        try:
            watermark_position = int(options.get('watermark_position', 2))
        except (TypeError, ValueError):
            return jsonify({'success': False, 'message': '水印位置无效'}), 400
        if watermark_position not in {1, 2, 3, 4, 5}:
            return jsonify({'success': False, 'message': '水印位置无效'}), 400
        if not compress_enabled and not watermark_enabled:
            return jsonify({'success': False, 'message': '请至少选择压缩或添加水印'}), 400

        base_dir = UPLOAD_CONFIG['VIDEO_UPLOAD_FOLDER']
        active_relative_path = None
        active_path = None
        for candidate in (video.compressed_path, video.original_path):
            candidate_path = os.path.join(base_dir, candidate or '')
            if candidate and os.path.isfile(candidate_path):
                active_relative_path = candidate
                active_path = candidate_path
                break
        if not active_path:
            return jsonify({'success': False, 'message': '当前视频文件不存在'}), 404

        # Work on a private copy so a failed repeat operation cannot damage the
        # card's currently playable file. The random name also avoids compressor
        # cache collisions with earlier derivatives.
        extension = os.path.splitext(active_path)[1] or '.mp4'
        staging_path = os.path.join(base_dir, f'reprocess-{uuid.uuid4().hex}{extension}')
        shutil.copy2(active_path, staging_path)

        target_video = video
        if mode == 'save_as':
            saved_original_path = os.path.join(
                base_dir, f'saved-copy-{uuid.uuid4().hex}{extension}'
            )
            shutil.copy2(active_path, saved_original_path)
            saved_original_relative = os.path.relpath(
                saved_original_path, base_dir
            ).replace('\\', '/')
            target_video = Video(
                title=video.title,
                tags=video.tags,
                machine_id=video.machine_id,
                remark=video.remark,
                search_field=video.search_field,
                uploader=video.uploader,
                original_path=saved_original_relative,
                thumbnail_path=video.thumbnail_path,
                compressed_path=None,
                original_width=video.original_width,
                original_height=video.original_height,
                duration=video.duration,
                file_size=os.path.getsize(active_path),
                compress_status='pending',
            )
            db.session.add(target_video)
            db.session.flush()

        target_video.compress_status = 'pending'
        db.session.commit()
        add_video_compress_task(
            video_id=target_video.id,
            original_file_path=staging_path,
            base_save_dir=base_dir,
            app_instance=app_instance,
            compress_enabled=compress_enabled,
            watermark_enabled=watermark_enabled,
            watermark_position=watermark_position,
            cleanup_source=True,
        )
        return jsonify({'success': True, 'message': '视频已加入处理队列', 'video_id': target_video.id})
    except Exception as error:
        if 'staging_path' in locals() and os.path.exists(staging_path):
            try:
                os.remove(staging_path)
            except OSError:
                pass
        if 'saved_original_path' in locals() and os.path.exists(saved_original_path):
            try:
                os.remove(saved_original_path)
            except OSError:
                pass
        db.session.rollback()
        print(f"手动处理视频失败: {error}")
        return jsonify({'success': False, 'message': str(error)}), 500

@video_bp.route('/videos/<int:video_id>', methods=['DELETE'])
@route_permission(ROUTE_VIDEO)
def delete_video(video_id):
    """删除视频"""
    try:
        video = Video.query.get(video_id)
        if not video:
            return jsonify({'success': False, 'message': '视频不存在'}), 404

        # 获取当前用户信息
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        # 记录删除前的视频数据
        video_data = {
            "title": video.title,
            "tags": video.tags,
            "machine_id": video.machine_id,
            "remark": video.remark,
            "original_path": video.original_path,
            "thumbnail_path": video.thumbnail_path,
            "compressed_path": video.compressed_path,
            "file_size": video.file_size,
            "uploader": video.uploader
        }

        # 设置软删除标记及相关信息，不删除物理文件
        video.is_deleted = 1
        video.delete_time = datetime.now()  # 记录删除时间
        video.delete_operator = user_role or 'system'  # 记录删除操作人
        db.session.commit()

        # 记录视频删除日志
        try:
            user_id = get_user_id_from_token()
            add_video_log(
                video_id=video.id,
                operation_type='delete',
                operator_id=user_id,
                details={
                    "action": "delete",
                    "user": user_role,
                    "video_data": video_data
                }
            )
        except Exception as log_error:
            print(f"记录视频删除日志失败: {str(log_error)}")

        return jsonify({
            'success': True,
            'message': '视频删除成功'
        })
    except Exception as e:
        db.session.rollback()
        print(f"删除视频失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@video_bp.route('/videos/machines', methods=['GET'])
@route_permission(ROUTE_VIDEO)
def get_machines_for_videos():
    """获取机器列表（用于视频关联）"""
    try:
        # 获取所有未删除的机器
        machines = Machine.query.filter_by(is_deleted=0).all()

        machine_list = []
        for machine in machines:
            machine_list.append({
                'id': machine.id,
                'model': machine.model,  # 机器型号作为ID
                'original_model': machine.original_model
            })

        return jsonify({
            'success': True,
            'data': machine_list
        })
    except Exception as e:
        print(f"获取机器列表失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# 获取已删除视频（回收站功能）
@video_bp.route('/videos/deleted', methods=['GET'])
@route_permission(ROUTE_VIDEO_MANAGE)
def get_deleted_videos():
    """获取已删除的视频列表（回收站）"""
    try:
        # 检查用户权限
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 10, type=int)
        search = request.args.get('search', '')

        # 构建查询
        pagination = Video.get_deleted_videos_paginated(
            page=page,
            per_page=per_page,
            search=search,
            is_admin=is_admin,
            uploader=get_user_role_from_token()
        )

        videos = pagination.items

        # 根据用户权限处理数据
        videos_data = []
        for video in videos:
            video_dict = video.to_dict()
            videos_data.append(video_dict)

        return jsonify({
            'success': True,
            'data': {
                'videos': videos_data,
                'total': pagination.total,
                'pages': pagination.pages,
                'current_page': page
            }
        })
    except Exception as e:
        print(f"获取已删除视频列表失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# 物理删除视频（从回收站彻底删除）
@video_bp.route('/videos/physical_delete', methods=['DELETE'])
@route_permission(ROUTE_VIDEO)
def physical_delete_videos():
    """物理删除视频（从回收站彻底删除）"""
    try:
        # 检查用户权限
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        data = request.get_json()
        video_ids = data.get('video_ids', [])

        if not video_ids:
            return jsonify({'success': False, 'message': '未选择要删除的视频'}), 400

        # 查询要删除的视频
        videos = Video.query.filter(Video.id.in_(video_ids)).all()

        # 获取视频详细信息用于日志记录（在删除前保存）
        video_details_for_logs = {}
        for video in videos:
            video_details_for_logs[video.id] = {
                "id": video.id,
                "title": video.title,
                "tags": video.tags,
                "machine_id": video.machine_id,
                "remark": video.remark,
                "original_path": video.original_path,
                "thumbnail_path": video.thumbnail_path,
                "compressed_path": video.compressed_path
            }

        for video in videos:
            # 删除物理文件
            if video.thumbnail_path:
                try:
                    full_thumbnail_path = os.path.join(".", "assets", "Media", "Videos", video.thumbnail_path)
                    if os.path.exists(full_thumbnail_path):
                        os.remove(full_thumbnail_path)
                except Exception as e:
                    print(f"删除缩略图文件失败: {str(e)}")

            if video.original_path:
                try:
                    full_original_path = os.path.join(".", "assets", "Media", "Videos", video.original_path)
                    if os.path.exists(full_original_path):
                        os.remove(full_original_path)
                except Exception as e:
                    print(f"删除原视频文件失败: {str(e)}")

            if video.compressed_path:
                try:
                    full_compressed_path = os.path.join(".", "assets", "Media", "Videos", video.compressed_path)
                    if os.path.exists(full_compressed_path):
                        os.remove(full_compressed_path)
                except Exception as e:
                    print(f"删除压缩视频文件失败: {str(e)}")

        # 从数据库彻底删除记录
        Video.query.filter(Video.id.in_(video_ids)).delete(synchronize_session=False)

        # 记录物理删除日志（必须在提交之前完成）
        try:
            user_id = get_user_id_from_token()
            user_role = get_user_role_from_token()
            # 使用之前保存的视频数据，而不是数据库对象（因为数据库对象会被删除）
            for video_id in video_ids:
                add_video_log(
                    video_id=video_id,
                    operation_type='physical_delete',
                    operator_id=user_id,
                    details={
                        "action": "physical_delete",
                        "user": user_role,
                        "title": video_details_for_logs[video_id]["title"],  # 使用保存的标题
                        "video_data": video_details_for_logs[video_id]  # 使用保存的完整视频数据
                    }
                )
        except Exception as log_error:
            print(f"记录视频物理删除日志失败: {str(log_error)}")

        db.session.commit()

        return jsonify({
            'success': True,
            'message': f'成功物理删除 {len(video_ids)} 个视频'
        })
    except Exception as e:
        db.session.rollback()
        print(f"物理删除视频失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# 恢复已删除的视频
@video_bp.route('/videos/restore', methods=['POST'])
@route_permission(ROUTE_VIDEO)
def restore_videos():
    """恢复已删除的视频"""
    try:
        # 检查用户权限
        user_role = get_user_role_from_token()
        is_admin = user_role == 'admin'

        data = request.get_json()
        video_ids = data.get('video_ids', [])

        if not video_ids:
            return jsonify({'success': False, 'message': '未选择要恢复的视频'}), 400

        # 查询要恢复的视频
        videos = Video.query.filter(Video.id.in_(video_ids), Video.is_deleted == 1).all()

        # 更新视频记录，清除删除标记和删除信息
        for video in videos:
            video.is_deleted = 0  # 取消删除标记
            video.delete_time = None  # 清除删除日期
            video.delete_operator = None  # 清除删除操作人

        db.session.commit()

        # 记录恢复视频日志
        try:
            user_id = get_user_id_from_token()
            user_role = get_user_role_from_token()
            for video in videos:
                add_video_log(
                    video_id=video.id,
                    operation_type='restore',
                    operator_id=user_id,
                    details={
                        "action": "restore",
                        "user": user_role,
                        "video_data": {
                            "id": video.id,
                            "title": video.title,
                            "restore_message": f"恢复视频ID: {video.id}"
                        }
                    }
                )
        except Exception as log_error:
            print(f"记录视频恢复日志失败: {str(log_error)}")

        return jsonify({
            'success': True,
            'message': f'成功恢复 {len(videos)} 个视频'
        })
    except Exception as e:
        db.session.rollback()
        print(f"恢复视频失败: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500



# 全局变量来存储应用实例
app_instance = None

def set_app_instance(app):
    global app_instance
    app_instance = app
    # The queue is in-memory; any pending Video rows at a fresh process start
    # are orphaned because their tasks cannot exist in the new process.
    try:
        pending_videos = Video.query.filter_by(compress_status='pending').all()
        if pending_videos:
            for video in pending_videos:
                video.compress_status = 'failed'
            db.session.commit()
    except Exception:
        db.session.rollback()
