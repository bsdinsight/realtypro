# -*- coding: utf-8 -*-
"""Cửa vào cho APP HIỆN TRƯỜNG.

App ghi xuống máy trước, gửi sau (xem ``src/lib/offline.ts`` của app).
Hai hệ quả mà mọi cửa vào ở đây phải chịu:

1. **Gửi lại là chuyện thường.** Sóng rớt đúng lúc máy chủ đã ghi xong
   mà câu trả lời chưa về tới máy — app không phân biệt được với "chưa
   ghi được" nên sẽ gửi lại. Mọi lệnh TẠO MỚI mang ``client_key``; thấy
   khoá cũ thì trả về bản ghi cũ, không tạo thêm.
2. **Bản ghi đích có thể chưa có id.** Chụp ảnh cho một lỗi vừa ghi lúc
   mất sóng: lúc chụp, lỗi đó mới nằm trên máy. Nên ảnh chỉ tới bản ghi
   đích bằng chính ``client_key`` của nó (``target_key``), máy chủ tự
   tìm ra.

App gọi thẳng các hàm này qua ``call_kw`` bằng tài khoản của người dùng,
nên quyền của hệ thống áp nguyên vẹn — ở đây KHÔNG sudo để ghi.
"""
from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

from .chong_trung import khoa_trung_thi_lam_lai


class RpSiteAppMixin(models.AbstractModel):
    """Khoá chống trùng + cửa ``ghi_tu_hien_truong`` cho một sổ.

    Ràng buộc UNIQUE phải khai ở TỪNG model dùng mixin: ràng buộc SQL
    khai trên lớp trừu tượng không chắc được chép sang bảng con.
    """
    _name = 'rp.site.app.mixin'
    _description = 'Ghi từ app hiện trường (chống trùng)'

    client_key = fields.Char(
        string='Khoá chống trùng', copy=False, index=True, readonly=True,
        help='Do app hiện trường sinh ra, duy nhất cho mỗi lần ghi. Gửi '
             'lại cùng khoá thì máy chủ trả về bản ghi cũ chứ không tạo '
             'thêm.')

    @api.model
    def ghi_tu_hien_truong(self, vals):
        """Tạo bản ghi từ app. Trả về id; gửi lại cùng khoá trả id cũ."""
        khoa = (vals or {}).get('client_key')
        if khoa:
            cu = self.search([('client_key', '=', khoa)], limit=1)
            if cu:
                return cu.id
        with khoa_trung_thi_lam_lai():
            return self.create(vals).id


# Sổ nào nhận ảnh từ app, và ảnh vào ô nào của sổ đó.
#
# Biên bản nghiệm thu dùng hộp "Hồ sơ chưa nộp" chứ không phải một ô ảnh
# riêng: hai hộp thả tệp cạnh nhau thì không ai đoán được hộp nào đi lên
# thư mục hồ sơ dự án. Khai bằng TÊN model, không import, vì module này
# không phụ thuộc module nghiệm thu.
ANH_VAO_O = {
    'rp.site.diary': 'attachment_ids',
    'rp.site.punch': 'attachment_ids',
    'rp.site.toolbox': 'attachment_ids',
    'rp.site.incident': 'attachment_ids',
    'rp.site.safety.inspection': 'attachment_ids',
    'rp.site.safety.inspection.line': 'attachment_ids',
    'rp.progress.acceptance': 'doc_pending_ids',
}


class IrAttachment(models.Model):
    _inherit = 'ir.attachment'

    rp_client_key = fields.Char(
        string='Khoá chống trùng (app hiện trường)', copy=False,
        index=True, readonly=True)

    _uniq_rp_client_key = models.Constraint(
        'UNIQUE(rp_client_key)', 'Khoá chống trùng của ảnh đã được dùng.')

    @api.model
    def anh_tu_hien_truong(self, vals):
        """Nhận một ảnh từ app và gắn vào chứng từ. Trả về id tệp.

        ``vals``:

        - ``client_key`` — khoá chống trùng của ẢNH;
        - ``name``, ``datas`` (base64), ``mimetype`` (mặc định JPEG),
          ``description`` (chú thích: hạng mục, giờ chụp, gốc/đã vẽ);
        - ``res_model`` — một trong ``ANH_VAO_O``;
        - đích, MỘT trong ba: ``res_id`` (bản ghi đã có id),
          ``target_key`` (``client_key`` của bản ghi tạo từ app),
          ``nhat_ky`` = ``{project_id, contract_id, date}`` (ảnh chụp từ
          nút camera: vào nhật ký của ngày, chưa có thì tạo Nháp).
        """
        vals = dict(vals or {})
        khoa = vals.get('client_key')
        if khoa:
            # sudo chỉ để TÌM: tệp gắn vào bản ghi mà người gửi lại không
            # còn quyền đọc thì search thường không thấy, rồi tạo lần hai
            # sẽ vấp ràng buộc UNIQUE thành lỗi khó hiểu.
            cu = self.sudo().search([('rp_client_key', '=', khoa)], limit=1)
            if cu:
                return cu.id
        model = vals.get('res_model')
        o = ANH_VAO_O.get(model)
        if not o or model not in self.env:
            raise UserError(_(
                'Ảnh từ app chỉ gắn được vào nhật ký, lỗi cần sửa, sổ an '
                'toàn hoặc biên bản nghiệm thu (nhận được "%s").', model))
        if not vals.get('datas'):
            raise UserError(_('Ảnh gửi lên rỗng.'))
        doc = self._rp_doc_nhan_anh(model, vals)
        doc.check_access('write')

        with khoa_trung_thi_lam_lai('rp_client_key'):
            anh = self.create({
                'name': vals.get('name') or 'anh-hien-truong.jpg',
                'datas': vals['datas'],
                'mimetype': vals.get('mimetype') or 'image/jpeg',
                'res_model': model,
                'res_id': doc.id,
                'description': vals.get('description') or False,
                'rp_client_key': khoa or False,
            })
        doc.write({o: [Command.link(anh.id)]})

        if model == 'rp.site.safety.inspection.line' and doc.punch_id:
            # Mục Không đạt đã sinh lỗi: ảnh đến sau cũng phải theo sang
            # lỗi, vì người sửa làm việc trên lỗi chứ không mở phiếu.
            doc.punch_id.write({'attachment_ids': [Command.link(anh.id)]})
        if model == 'rp.site.diary' and doc.state == 'confirmed':
            # Không chặn: ảnh là bằng chứng, chặn thì mất ảnh. Nhưng nhật
            # ký đã xác nhận mà có thêm thứ mới thì phải để lại dấu.
            doc.message_post(body=_(
                'Thêm ảnh "%s" từ app sau khi nhật ký đã xác nhận.',
                anh.name))
        return anh.id

    @api.model
    def _rp_doc_nhan_anh(self, model, vals):
        Doc = self.env[model]
        if vals.get('nhat_ky'):
            if model != 'rp.site.diary':
                raise UserError(_('Đích "nhật ký của ngày" chỉ dùng cho '
                                  'nhật ký thi công.'))
            nk = vals['nhat_ky']
            return Doc.browse(Doc.nhat_ky_cua_ngay(
                nk.get('project_id'), nk.get('contract_id'), nk.get('date')))
        if vals.get('res_id'):
            doc = Doc.browse(vals['res_id']).exists()
            if not doc:
                raise UserError(_(
                    'Chứng từ nhận ảnh không còn trên hệ thống (%(m)s #%(i)s).',
                    m=model, i=vals['res_id']))
            return doc
        if vals.get('target_key'):
            if 'client_key' not in Doc._fields:
                raise UserError(_('"%s" không nhận ảnh theo khoá của app.',
                                  model))
            doc = Doc.search([('client_key', '=', vals['target_key'])],
                             limit=1)
            if not doc:
                raise UserError(_(
                    'Chưa thấy trên hệ thống chứng từ mà ảnh này thuộc về — '
                    'chứng từ đó chưa gửi lên được hoặc đã bị từ chối.'))
            return doc
        raise UserError(_('Ảnh gửi lên không nói gắn vào chứng từ nào.'))


class RpSiteDiary(models.Model):
    _inherit = 'rp.site.diary'

    @api.model
    def nhat_ky_cua_ngay(self, project_id, contract_id, date):
        """Id nhật ký của một công trường trong một ngày; chưa có thì tạo Nháp.

        Ràng buộc "mỗi ngày một nhật ký" là UNIQUE(project, contract,
        date), mà hợp đồng trống thì Postgres coi hai giá trị NULL là
        khác nhau — nên phải tìm đúng cả trường hợp hợp đồng trống ở đây,
        không trông vào ràng buộc.
        """
        if not project_id or not date:
            raise UserError(_('Nhật ký của ngày cần dự án và ngày.'))
        dom = [('project_id', '=', project_id),
               ('contract_id', '=', contract_id or False),
               ('date', '=', date)]
        nk = self.search(dom, limit=1)
        if not nk:
            nk = self.create({'project_id': project_id,
                              'contract_id': contract_id or False,
                              'date': date})
        return nk.id


class ReProject(models.Model):
    _inherit = 're.project'

    hse_alert_user_ids = fields.Many2many(
        'res.users', 're_project_hse_alert_user_rel', 'project_id', 'user_id',
        string='Người nhận cảnh báo an toàn',
        help='Có sự cố an toàn ghi cho dự án này thì mỗi người ở đây nhận '
             'một việc cần làm hạn trong ngày kèm thông báo. Thường là chỉ '
             'huy trưởng và cán bộ an toàn của dự án.')
