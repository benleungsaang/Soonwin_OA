import json
import base64
import binascii
import io
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
import bleach
from bleach.css_sanitizer import CSSSanitizer
from bs4 import BeautifulSoup
from flask import Blueprint, abort, jsonify, request, send_file
from sqlalchemy import update, or_
from extensions import db
from app.models.rich_document import RichDocument, RichMedia, RichPageDefaults, RichPageCompany
from app.utils.auth_utils import require_auth, get_user_id_from_token, is_admin_user

rich_document_bp = Blueprint('rich_document', __name__)
TAGS = ['p','div','span','br','h1','h2','h3','h4','b','strong','i','em','u','s','strike','ul','ol','li','blockquote','table','tbody','thead','tr','th','td','a','img','video','hr','font','sup','sub']
CSS = CSSSanitizer(allowed_css_properties=['color','background-color','font-size','font-family','font-weight','font-style','text-decoration','text-align','line-height','width','height','max-width','max-height','margin','margin-left','margin-right','margin-top','margin-bottom','display','border','border-color','border-width','border-style','padding','vertical-align'])
ATTR = {'*':['style','class'], 'a':['href','title','target','rel'], 'img':['data-media-id','alt','width','height'], 'video':['data-media-id','controls','preload','width','height'], 'td':['colspan','rowspan'], 'th':['colspan','rowspan'], 'font':['size','color','face']}

def root():
    path = os.environ.get('OA_RICH_MEDIA_DIR')
    if not path: abort(503, description='文档媒体目录未配置')
    p = Path(path).resolve(); p.mkdir(parents=True, exist_ok=True); return p

def doc_or_404(doc_id, deleted=False, write=False):
    d = db.session.get(RichDocument, doc_id)
    if not d or bool(d.deleted_at) != deleted: abort(404)
    owner = d.owner == get_user_id_from_token()
    if write and d.is_shared and not owner: abort(403, description='共享文档只能另存为')
    if not owner and not is_admin_user() and (write or deleted or not d.is_shared): abort(404)
    return d

def data(d, content=False):
    result = dict(id=d.id, owner=d.owner, is_shared=d.is_shared, can_edit=(d.owner == get_user_id_from_token() or (is_admin_user() and not d.is_shared)), title=d.title, version=d.version, created_at=d.created_at.isoformat(), updated_at=d.updated_at.isoformat(), deleted_at=d.deleted_at.isoformat() if d.deleted_at else None)
    if content: result.update(html=d.html, watermark=json.loads(d.watermark), page_settings=json.loads(d.page_settings))
    return result

# Common values are stored in each document as a snapshot.  Only the
# administrator can change them; ordinary editors can only preserve them.
COMMON = {'company_name', 'company_address', 'header_name', 'header_website',
          'home_logo', 'footer_logo', 'home_logo_left', 'home_logo_top', 'home_logo_width',
          'company_right', 'company_top', 'company_name_size', 'company_info_size',
          'header_right', 'header_top', 'header_name_size', 'header_website_size',
          'header_name_bold', 'header_website_bold', 'footer_right', 'footer_bottom',
          'footer_width', 'page_number_bottom'}
FLAGS = {'company_enabled', 'correspondence_enabled', 'header_enabled', 'footer_enabled', 'page_number_enabled'}
PERSONAL = {'from_name', 'mobile', 'company_email'}
DOCUMENT = {'to', 'attn', 'date', 'page_number_position', 'page_number_format'}
NUMBERS = {'home_logo_left':(0,100), 'home_logo_top':(0,80), 'home_logo_width':(5,100),
           'company_right':(0,100), 'company_top':(0,80), 'company_name_size':(6,36), 'company_info_size':(1,24),
           'header_right':(0,100), 'header_top':(0,80), 'header_name_size':(6,36), 'header_website_size':(6,24),
           'footer_right':(0,100), 'footer_bottom':(0,80), 'footer_width':(5,100), 'page_number_bottom':(0,80)}
BOLD = {'header_name_bold', 'header_website_bold'}
LOGOS = {'home_logo', 'footer_logo'}

COMPANY_DEFAULTS = {'company_name':'', 'company_address':'', 'header_name':'', 'header_website':'',
 'home_logo':'builtin', 'footer_logo':'builtin', 'home_logo_left':18, 'home_logo_top':18, 'home_logo_width':36,
 'company_right':18, 'company_top':18, 'company_name_size':12, 'company_info_size':9,
 'header_right':18, 'header_top':4, 'header_name_size':11, 'header_website_size':8,
 'header_name_bold':True, 'header_website_bold':False, 'footer_right':18, 'footer_bottom':3,
 'footer_width':27, 'page_number_bottom':3}

def clean_page_settings(value, defaults=False):
    if not isinstance(value, dict): abort(400, description='页面设置无效')
    allowed = COMMON | FLAGS | PERSONAL | (set() if defaults else DOCUMENT)
    result = {}
    for key, v in value.items():
        if key not in allowed: continue
        if key in NUMBERS:
            lo, hi = NUMBERS[key]
            if type(v) not in (int, float) or not lo <= v <= hi: abort(400, description='页面尺寸超出范围')
        elif key in FLAGS | BOLD:
            if type(v) is not bool: abort(400, description='页面设置无效')
        elif key in LOGOS:
            if not isinstance(v, str) or len(v) > 1_400_000: abort(400, description='图片过大')
            if v and v != 'builtin':
                try:
                    from PIL import Image
                    prefix, encoded = v.split(',', 1)
                    if prefix not in ('data:image/png;base64', 'data:image/jpeg;base64', 'data:image/webp;base64'): raise ValueError()
                    raw = base64.b64decode(encoded, validate=True)
                    if len(raw) > 1_000_000: raise ValueError()
                    image = Image.open(io.BytesIO(raw))
                    if image.format not in ('PNG', 'JPEG', 'WEBP') or image.width * image.height > 16000000: raise ValueError()
                    image.verify()
                except (ValueError, binascii.Error, OSError, Image.DecompressionBombError): abort(400, description='图片格式无效或过大')
        elif not isinstance(v, str) or len(v) > 1000: abort(400, description='页面设置无效')
        if key == 'page_number_position' and v not in ('left', 'center', 'right'): abort(400)
        if key == 'page_number_format' and v not in ('page', 'total'): abort(400)
        result[key] = v
    return result

def company_settings():
    row = db.session.get(RichPageCompany, 1)
    return {**COMPANY_DEFAULTS, **(json.loads(row.settings) if row else {})}

def clean_company_settings(raw):
    if not isinstance(raw, dict) or set(raw) - COMMON: abort(400)
    value = {**COMPANY_DEFAULTS, **clean_page_settings(raw)}
    def ratio(key):
        src = value[key]
        if not src or src == 'builtin': return 1201 / 2756
        from PIL import Image
        img = Image.open(io.BytesIO(base64.b64decode(src.split(',', 1)[1])))
        return img.height / img.width
    home_height = value['home_logo_width'] * ratio('home_logo') if value['home_logo'] else 0
    footer_height = value['footer_width'] * ratio('footer_logo') if value['footer_logo'] else 0
    if (value['home_logo_left'] + value['home_logo_width'] + value['company_right'] > 195
        or value['home_logo_top'] + home_height > 250
        or value['footer_right'] + value['footer_width'] > 195
        or value['footer_bottom'] + footer_height > 100):
        abort(400, description='LOGO 尺寸或位置超出页面范围')
    return value

@rich_document_bp.route('/rich-documents/page-company', methods=['GET', 'PUT'])
@require_auth
def page_company():
    if request.method == 'GET': return jsonify(company_settings())
    if not is_admin_user(): abort(403)
    raw = request.get_json(silent=True) or {}
    value = clean_company_settings(raw)
    row = db.session.get(RichPageCompany, 1)
    if row is None:
        row = RichPageCompany(id=1, settings='{}'); db.session.add(row)
    row.settings = json.dumps(value, ensure_ascii=False)
    db.session.commit()
    return jsonify(value)

@rich_document_bp.route('/rich-documents/page-settings', methods=['PUT'])
@require_auth
def apply_page_settings():
    raw = request.get_json(silent=True) or {}
    if not isinstance(raw, dict) or set(raw) - {'defaults', 'company'} or 'defaults' not in raw:
        abort(400, description='页面设置无效')

    defaults_raw = raw['defaults']
    allowed_defaults = PERSONAL | FLAGS | {'page_number_position', 'page_number_format'}
    if not isinstance(defaults_raw, dict) or set(defaults_raw) - allowed_defaults:
        abort(403)

    is_admin = is_admin_user()
    company_value = None
    if is_admin:
        if 'company' not in raw:
            abort(400, description='缺少公司页面设置')
        company_value = clean_company_settings(raw['company'])
    elif 'company' in raw:
        abort(403)

    owner = get_user_id_from_token()
    defaults_row = db.session.get(RichPageDefaults, owner)
    previous = json.loads(defaults_row.settings) if defaults_row else {}
    defaults_value = {k: v for k, v in previous.items() if k in COMMON}
    defaults_value.update(clean_page_settings(defaults_raw))
    if defaults_row is None:
        defaults_row = RichPageDefaults(owner=owner, settings='{}')
        db.session.add(defaults_row)
    defaults_row.settings = json.dumps(defaults_value, ensure_ascii=False)

    if is_admin:
        company_row = db.session.get(RichPageCompany, 1)
        if company_row is None:
            company_row = RichPageCompany(id=1, settings='{}')
            db.session.add(company_row)
        company_row.settings = json.dumps(company_value, ensure_ascii=False)

    # Both settings groups commit together, so an Apply cannot save only one tab group.
    db.session.commit()
    return jsonify({'defaults': defaults_value, 'company': company_value})

@rich_document_bp.route('/rich-documents/page-defaults', methods=['GET', 'PUT'])
@require_auth
def page_defaults():
    owner = get_user_id_from_token()
    row = db.session.get(RichPageDefaults, owner)
    previous = json.loads(row.settings) if row else {}
    if request.method == 'GET': return jsonify(previous)
    raw = request.get_json(silent=True) or {}
    if not isinstance(raw, dict) or set(raw) - (PERSONAL | FLAGS | {'page_number_position', 'page_number_format'}): abort(403)
    # Keep legacy company values for old documents and upgrades, but never allow
    # an ordinary defaults update to change them.
    value = {k:v for k,v in previous.items() if k in COMMON}
    value.update(clean_page_settings(raw))
    if row is None:
        row = RichPageDefaults(owner=owner, settings='{}'); db.session.add(row)
    row.settings = json.dumps(value, ensure_ascii=False)
    db.session.commit()
    return jsonify(value)

def verify_company_snapshot(proposed, existing=None):
    if is_admin_user(): return proposed
    current = company_settings()
    previous = current if existing is None else {**COMPANY_DEFAULTS, **existing}
    # A user may explicitly adopt the complete current company configuration,
    # or keep the document's snapshot, but may not invent or mix public values.
    if any(key in proposed and proposed[key] != previous[key] for key in COMMON):
        if not all(key in proposed and proposed[key] == current[key] for key in COMMON):
            abort(403, description='公司公共页面设置只能使用当前设置或文件原设置')
        previous = current
    for key in COMMON:
        proposed[key] = previous[key]
    return proposed

def clean_html(value, doc_id):
    if not isinstance(value,str) or len(value)>5_000_000: abort(400, description='文档内容无效或过大')
    cleaned=bleach.clean(value, tags=TAGS, attributes=ATTR, protocols=['http','https','mailto'], css_sanitizer=CSS, strip=True)
    soup=BeautifulSoup(cleaned,'html.parser')
    for node in soup.find_all(['img','video']):
        mid=node.get('data-media-id','')
        media=db.session.get(RichMedia,mid)
        if not media or media.document_id != doc_id: abort(400, description='无效媒体引用')
    return str(soup)

@rich_document_bp.route('/rich-documents', methods=['GET','POST'])
@require_auth
def documents():
    if request.method == 'POST':
        if request.mimetype != 'multipart/form-data':
            abort(400, description='请提交文档内容')
        try:
            payload = json.loads(request.form.get('document', ''))
        except (ValueError, TypeError):
            abort(400, description='文档数据无效')
        if not isinstance(payload, dict):
            abort(400, description='文档数据无效')
        title = payload.get('title')
        html = payload.get('html')
        watermark = payload.get('watermark')
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
            abort(400, description='文档名称无效')
        if not isinstance(html, str) or len(html) > 5_000_000:
            abort(400, description='文档内容无效或过大')
        if not isinstance(watermark, dict) or len(json.dumps(watermark, ensure_ascii=False)) > 10000:
            abort(400, description='水印设置无效')
        soup = BeautifulSoup(html, 'html.parser')
        mapping = {}
        created_paths = []
        now = datetime.utcnow()
        page_settings = clean_page_settings(payload.get('page_settings', {}))
        source = doc_or_404(payload['source_id']) if type(payload.get('source_id')) is int else None
        page_settings = verify_company_snapshot(page_settings, json.loads(source.page_settings) if source else None)
        d = RichDocument(owner=get_user_id_from_token(), title=title.strip(), html='',
                         watermark=json.dumps(watermark, ensure_ascii=False), page_settings=json.dumps(page_settings, ensure_ascii=False), version=1,
                         created_at=now, updated_at=now)
        try:
            db.session.add(d)
            db.session.flush()
            for node in soup.find_all(['img', 'video']):
                pending_id = node.get('data-media-id', '')
                if not isinstance(pending_id, str) or not pending_id.startswith('pending-') or len(pending_id) != 40:
                    abort(400, description='新文档媒体引用无效')
                try:
                    uuid.UUID(hex=pending_id[8:])
                except ValueError:
                    abort(400, description='新文档媒体引用无效')
                if pending_id not in mapping:
                    file = request.files.get(pending_id)
                    if not file or not (file.mimetype.startswith('image/') or file.mimetype.startswith('video/')) or file.mimetype == 'image/svg+xml':
                        abort(400, description='媒体文件无效')
                    mid = uuid.uuid4().hex
                    path = root() / mid
                    with path.open('xb') as output:
                        created_paths.append(path)
                        shutil.copyfileobj(file.stream, output)
                    db.session.add(RichMedia(id=mid, document_id=d.id,
                        filename=os.path.basename(file.filename or '')[:255], mime=file.mimetype,
                        size=path.stat().st_size))
                    mapping[pending_id] = mid
                node['data-media-id'] = mapping[pending_id]
            db.session.flush()
            d.html = clean_html(str(soup), d.id)
            db.session.commit()
        except Exception:
            db.session.rollback()
            for path in created_paths:
                path.unlink(missing_ok=True)
            raise
        return jsonify(**data(d, True), media_map=mapping), 201
    trash=request.args.get('trash') == '1'
    if trash and not is_admin_user(): abort(403)
    q=RichDocument.query.filter(RichDocument.deleted_at.isnot(None) if trash else RichDocument.deleted_at.is_(None))
    if not is_admin_user(): q=q.filter(or_(RichDocument.owner == get_user_id_from_token(), RichDocument.is_shared.is_(True)))
    term=request.args.get('q','').strip()[:200]
    if term: q=q.filter(RichDocument.title.contains(term,autoescape=True))
    return jsonify([data(d) for d in q.order_by(RichDocument.updated_at.desc()).limit(500)])

@rich_document_bp.route('/rich-documents/<int:doc_id>', methods=['GET','PUT','DELETE'])
@require_auth
def document(doc_id):
    d=doc_or_404(doc_id, write=request.method != 'GET')
    if request.method == 'GET': return jsonify(data(d,True))
    if request.method == 'DELETE':
        d.deleted_at=datetime.utcnow(); d.version+=1; db.session.commit(); return jsonify(ok=True)
    payload=request.get_json(silent=True) or {}; version=payload.get('version')
    if type(version) is not int: abort(400)
    title=str(payload.get('title','')).strip()[:200]
    if not title: abort(400,description='标题不能为空')
    html=clean_html(payload.get('html',''), doc_id)
    wm=payload.get('watermark',{})
    if not isinstance(wm,dict) or len(json.dumps(wm,ensure_ascii=False))>10000: abort(400)
    page_settings = clean_page_settings(payload.get('page_settings', json.loads(d.page_settings)))
    page_settings = verify_company_snapshot(page_settings, json.loads(d.page_settings))
    result=db.session.execute(update(RichDocument).where(RichDocument.id==doc_id, RichDocument.version==version, RichDocument.deleted_at.is_(None)).values(title=title,html=html,watermark=json.dumps(wm,ensure_ascii=False),page_settings=json.dumps(page_settings, ensure_ascii=False),version=version+1,updated_at=datetime.utcnow()))
    if not result.rowcount: db.session.rollback(); return jsonify(error='文档已被修改，请重新打开后处理'),409
    db.session.commit(); db.session.expire_all(); return jsonify(data(db.session.get(RichDocument,doc_id),True))

@rich_document_bp.route('/rich-documents/<int:doc_id>/sharing', methods=['PUT'])
@require_auth
def sharing(doc_id):
    d = doc_or_404(doc_id, write=True)
    if d.owner != get_user_id_from_token(): abort(403)
    payload = request.get_json(silent=True) or {}
    if type(payload.get('is_shared')) is not bool: abort(400)
    d.is_shared = payload['is_shared']
    db.session.commit()
    return jsonify(data(d))

@rich_document_bp.route('/rich-documents/<int:doc_id>/copy', methods=['POST'])
@require_auth
def copy_document(doc_id):
    source = doc_or_404(doc_id)
    payload = request.get_json(silent=True) or {}
    title = payload.get('title', '')
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
        abort(400, description='标题不能为空或过长')
    # The editor may supply its current unsaved content. It must still be
    # based on the latest saved version, and its media must belong to source.
    source_html = source.html
    source_watermark = source.watermark
    source_page_settings = source.page_settings
    if 'html' in payload or 'watermark' in payload or 'version' in payload:
        version = payload.get('version')
        if type(version) is not int or version != source.version:
            return jsonify(error='原文档已被修改，请重新打开后处理'), 409
        source_html = clean_html(payload.get('html'), source.id)
        watermark = payload.get('watermark')
        if not isinstance(watermark, dict) or len(json.dumps(watermark, ensure_ascii=False)) > 10000:
            abort(400, description='水印设置无效')
        source_watermark = json.dumps(watermark, ensure_ascii=False)
        candidate = clean_page_settings(payload.get('page_settings', json.loads(source.page_settings)))
        candidate = verify_company_snapshot(candidate, json.loads(source.page_settings))
        source_page_settings = json.dumps(candidate, ensure_ascii=False)
    now = datetime.utcnow()
    copied = RichDocument(owner=get_user_id_from_token(), title=title.strip(), html='',
                          watermark=source_watermark, page_settings=source_page_settings, version=1, created_at=now, updated_at=now)
    created_paths = []
    try:
        db.session.add(copied)
        db.session.flush()
        soup = BeautifulSoup(source_html, 'html.parser')
        mapping = {}
        for node in soup.find_all(['img', 'video']):
            old_id = node.get('data-media-id', '')
            if old_id not in mapping:
                original = db.session.get(RichMedia, old_id)
                if not original or original.document_id != source.id:
                    abort(400, description='原文档包含无效媒体')
                new_id = uuid.uuid4().hex
                destination = root() / new_id
                # Exclusive creation prevents overwriting any existing media.
                with (root() / original.id).open('rb') as reader, destination.open('xb') as writer:
                    created_paths.append(destination)
                    shutil.copyfileobj(reader, writer)
                db.session.add(RichMedia(id=new_id, document_id=copied.id, filename=original.filename,
                                         mime=original.mime, size=original.size))
                mapping[old_id] = new_id
            node['data-media-id'] = mapping[old_id]
        copied.html = str(soup)
        db.session.commit()
    except Exception:
        db.session.rollback()
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise
    return jsonify(data(copied, True)), 201

@rich_document_bp.route('/rich-documents/<int:doc_id>/restore', methods=['POST'])
@require_auth
def restore(doc_id):
    if not is_admin_user(): abort(403)
    d=doc_or_404(doc_id,True); d.deleted_at=None; d.version+=1; db.session.commit(); return jsonify(ok=True)

@rich_document_bp.route('/rich-documents/<int:doc_id>/permanent', methods=['DELETE'])
@require_auth
def permanent(doc_id):
    if not is_admin_user(): abort(403)
    d=doc_or_404(doc_id,True); items=RichMedia.query.filter_by(document_id=doc_id).all(); paths=[root()/m.id for m in items]
    for m in items: db.session.delete(m)
    db.session.delete(d); db.session.commit()
    for p in paths:
        try: p.unlink(missing_ok=True)
        except OSError: pass
    return jsonify(ok=True)

@rich_document_bp.route('/rich-documents/<int:doc_id>/media', methods=['POST'])
@require_auth
def upload(doc_id):
    doc_or_404(doc_id, write=True); f=request.files.get('file')
    if not f or not (f.mimetype.startswith('image/') or f.mimetype.startswith('video/')) or f.mimetype in ('image/svg+xml','text/html'): abort(400)
    mid=uuid.uuid4().hex; path=root()/mid; f.save(path); size=path.stat().st_size
    try:
        db.session.add(RichMedia(id=mid,document_id=doc_id,filename=os.path.basename(f.filename or '')[:255],mime=f.mimetype,size=size)); db.session.commit()
    except Exception:
        path.unlink(missing_ok=True); raise
    return jsonify(id=mid),201

@rich_document_bp.route('/rich-documents/<int:doc_id>/media/<mid>', methods=['GET'])
@require_auth
def media(doc_id,mid):
    doc_or_404(doc_id); m=db.session.get(RichMedia,mid)
    if not m or m.document_id != doc_id: abort(404)
    path=root()/m.id
    if not path.is_file(): abort(404)
    response=send_file(path,mimetype=m.mime,conditional=True,download_name=m.filename)
    response.headers['Cache-Control']='private, no-store'; response.headers['X-Content-Type-Options']='nosniff'; return response

@rich_document_bp.route('/rich-documents/me', methods=['GET'])
@require_auth
def current_user():
    return jsonify(admin=is_admin_user(), owner=get_user_id_from_token())
