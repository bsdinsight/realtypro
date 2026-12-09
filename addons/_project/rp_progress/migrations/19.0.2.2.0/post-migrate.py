# -*- coding: utf-8 -*-
"""Băm lại chữ ký biên bản nghiệm thu sau khi bỏ trạng thái/ngày duyệt
khỏi nội dung chịu trách nhiệm.

Nội dung băm đổi thì mọi chữ ký cũ sẽ tự báo "đã sửa sau khi ký" dù
không ai sửa gì. Nên với TỪNG chữ ký: dựng lại chuỗi theo cách băm CŨ;
khớp mã băm đã lưu thì thay bằng mã băm theo cách MỚI.

Dựng theo cách cũ với MỌI trạng thái và ngày duyệt có thể có lúc ký, chứ
không chỉ giá trị hiện tại: chữ ký ký lúc "Đã đề xuất" rồi biên bản được
Duyệt đã bị cách cũ làm vỡ oan — đó chính là lỗi đang sửa — trong khi
khối lượng không ai đụng. Khớp với một biến thể nào đó nghĩa là phần nội
dung (mọi thứ trừ trạng thái/ngày duyệt) y nguyên lúc ký. Không khớp biến
thể nào thì nội dung đã bị sửa thật: để nguyên, băm lại cho nó là xoá dấu
vết một lần sửa thật.
"""
import hashlib
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def _bam(s):
    return hashlib.sha256((s or '').encode('utf-8')).hexdigest()


def _payload_cu(rec, state, date_approved):
    """Chép nguyên cách băm của bản 19.0.2.1.0 — đừng sửa hàm này.

    ``state``/``date_approved`` truyền vào thay vì đọc từ bản ghi, để
    dựng lại đúng chuỗi lúc ký dù biên bản đã đi tiếp trong luồng duyệt.
    """
    tt = dict(rec._fields['state'].selection)
    dong = []
    for l in rec.line_ids.sorted('id'):
        dong.append('  %s | %s | đơn giá %.2f | KL kỳ %s | luỹ kế %s '
                    '| tiền kỳ %.2f' % (
                        (l.structure_id.display_name
                         if l.structure_id else ''),
                        (l.description or ''),
                        (l.unit_price or 0.0),
                        (l.quantity_this_period or 0.0),
                        (l.quantity_to_date or 0.0),
                        (l.amount_this_period or 0.0)))
    return '\n'.join([
        'Số biên bản: %s' % (rec.name or ''),
        'Hợp đồng: %s' % (rec.contract_id.name or ''),
        'Nhà thầu: %s' % (rec.contractor_id.display_name or ''),
        'Kỳ: %s/%s' % (rec.report_month or '', rec.report_year or ''),
        'Ngày trình: %s' % (rec.date_submitted or ''),
        'Ngày duyệt: %s' % (date_approved or ''),
        'Đại diện nhà thầu: %s' % (rec.representative_contractor or ''),
        'Đại diện chủ đầu tư: %s' % (rec.representative_owner or ''),
        'Giá trị kỳ này: %.2f' % (rec.total_value_period or 0.0),
        'Giá trị luỹ kế: %.2f' % (rec.total_value_to_date or 0.0),
        'Trạng thái: %s' % tt.get(state, state or ''),
        'Số dòng khối lượng: %s' % len(rec.line_ids),
    ] + dong)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    sigs = env['re.signature'].search(
        [('res_model', '=', 'rp.progress.acceptance')])
    trang_thai = [k for k, _v in
                  env['rp.progress.acceptance']._fields['state'].selection]
    doi = giu = 0
    for s in sigs:
        doc = env['rp.progress.acceptance'].browse(s.res_id).exists()
        if not doc:
            continue
        bien_the = {_bam(_payload_cu(doc, st, nd))
                    for st in trang_thai
                    for nd in {doc.date_approved, False}}
        if s.doc_hash not in bien_the:
            giu += 1
            continue
        moi = _bam(doc._sign_payload())
        if moi != s.doc_hash:
            cr.execute('UPDATE re_signature SET doc_hash = %s WHERE id = %s',
                       (moi, s.id))
            doi += 1
    _logger.info('rp_progress 19.0.2.2.0: băm lại %s chữ ký nghiệm thu, '
                 'giữ nguyên %s chữ ký có khối lượng đã bị sửa sau khi ký.',
                 doi, giu)
