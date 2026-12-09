# -*- coding: utf-8 -*-
"""Mixin cho mọi chứng từ ký được.

Model nào muốn ký chỉ cần thêm ``re.signable`` vào ``_inherit`` rồi viết
``_sign_payload()``. Viết cái đó là việc PHẢI nghĩ, không phải thủ tục:
nó quyết định chữ ký bảo chứng cho những gì. Bỏ sót một trường quyết
định (số ngày gia hạn, số tiền) thì sửa trường đó xong chữ ký vẫn báo
hợp lệ — tệ hơn là không có chữ ký, vì giờ có cả một tấm ảnh nói rằng
đã duyệt.
"""
from contextlib import contextmanager

from psycopg2 import IntegrityError

from odoo import _, api, fields, models
from odoo.exceptions import ConcurrencyError, UserError


@contextmanager
def khoa_trung_thi_lam_lai(cot='client_key'):
    """Hai lượt gửi CÙNG khoá chống trùng tới máy chủ cùng lúc.

    App chờ 15 giây không thấy trả lời thì gửi lại, trong khi lượt cũ vẫn
    đang chạy trên máy chủ. Cả hai cùng tìm khoá, cùng không thấy, cùng
    tạo — lượt về sau vấp UNIQUE, app báo "bị từ chối" cho một chữ ký
    thật ra ĐÃ LÊN. Ném ``ConcurrencyError`` thì Odoo chạy lại cả lượt
    bằng giao dịch mới; lúc đó bước tìm khoá thấy chữ ký của lượt kia.

    Bản giống hệt ở ``rp_site/models/chong_trung.py`` (hai module không
    phụ thuộc nhau).
    """
    try:
        yield
    except IntegrityError as e:
        rang_buoc = getattr(getattr(e, 'diag', None), 'constraint_name', '') or ''
        if cot in rang_buoc:
            raise ConcurrencyError(
                'Khoá chống trùng %s đang được một lượt gửi khác ghi — chạy '
                'lại để lấy bản ghi của lượt đó.' % rang_buoc) from e
        raise


class ReSignable(models.AbstractModel):
    _name = 're.signable'
    _description = 'Chứng từ ký được'

    signature_ids = fields.One2many(
        're.signature', 'res_id', string='Chữ ký',
        domain=lambda self: [('res_model', '=', self._name)])
    sign_count = fields.Integer(
        string='Số chữ ký', compute='_compute_sign_state')
    sign_state = fields.Selection(
        [('unsigned', 'Chưa ký'),
         ('signed', 'Đã ký'),
         ('broken', 'Đã sửa sau khi ký')],
        string='Tình trạng ký', compute='_compute_sign_state')
    sign_warning = fields.Char(
        string='Cảnh báo chữ ký', compute='_compute_sign_state')
    sign_hash = fields.Char(
        string='Mã băm hiện hành', compute='_compute_sign_hash',
        help='Mã băm của nội dung chịu trách nhiệm NGAY LÚC ĐỌC. App hiện '
             'trường đọc mã này cùng nội dung đem cho người ký xem, rồi '
             'gửi lại khi ký: biên bản đổi trong lúc chờ sóng thì hai mã '
             'lệch và chữ ký bị từ chối.')

    # ------------------------------------------------------------------
    def _sign_payload(self):
        """Chuỗi chuẩn tắc của phần NỘI DUNG CHỊU TRÁCH NHIỆM.

        Bắt buộc ghi đè. Không ghi đè thì chữ ký không bảo chứng gì, nên
        ở đây báo lỗi thẳng chứ không trả về một giá trị mặc định nghe
        có vẻ an toàn.
        """
        raise NotImplementedError(
            'Model %s kế thừa re.signable thì phải khai _sign_payload()'
            % self._name)

    def _compute_sign_hash(self):
        Sig = self.env['re.signature']
        for rec in self:
            rec.sign_hash = Sig._bam(rec._sign_payload()) if rec.id else False

    def _compute_sign_state(self):
        for rec in self:
            chu_ky = rec.signature_ids
            rec.sign_count = len(chu_ky)
            if not chu_ky:
                rec.sign_state = 'unsigned'
                rec.sign_warning = False
                continue
            hong = chu_ky.filtered(lambda s: not s.is_valid)
            if hong:
                rec.sign_state = 'broken'
                rec.sign_warning = _(
                    '%(n)s trên %(t)s chữ ký không còn hợp lệ — nội dung '
                    'chứng từ đã bị sửa sau khi ký. Phải huỷ chữ ký cũ và '
                    'ký lại thì mới có giá trị.',
                    n=len(hong), t=len(chu_ky))
            else:
                rec.sign_state = 'signed'
                rec.sign_warning = False

    # ------------------------------------------------------------------
    # Ma trận phê duyệt
    # ------------------------------------------------------------------
    def _approval_amount(self):
        """Giá trị dùng để khớp ngưỡng trong luật phê duyệt.

        Ghi đè ở từng chứng từ. Mặc định 0 nghĩa là mọi luật có cận dưới
        đều không áp — an toàn, vì thà không đòi chữ ký còn hơn đòi nhầm
        rồi chặn một chứng từ lẽ ra trôi được.
        """
        return 0.0

    def _approval_project(self):
        """Dự án của chứng từ, để lọc luật theo dự án."""
        self.ensure_one()
        if 'project_id' in self._fields:
            return self.project_id
        return self.env['re.project'].browse()

    approval_rule_ids = fields.Many2many(
        're.approval.rule', string='Bước duyệt áp dụng',
        compute='_compute_approval')
    approval_missing = fields.Char(
        string='Còn thiếu chữ ký', compute='_compute_approval')
    approval_ok = fields.Boolean(
        string='Đủ chữ ký theo luật', compute='_compute_approval')

    def _compute_approval(self):
        from odoo.addons.re_sign.models.re_signature import VAI
        ten_vai = dict(VAI)
        Rule = self.env['re.approval.rule']
        for rec in self:
            luat = Rule._luat_cho(rec)
            rec.approval_rule_ids = luat
            # Chỉ tính chữ ký CÒN HỢP LỆ. Chữ ký đã vỡ vì sửa nội dung
            # mà vẫn tính là đủ thì cả ma trận này thành trang trí.
            da_ky = set(rec.signature_ids.filtered('is_valid').mapped('role'))
            thieu = [ten_vai.get(r.role, r.role)
                     for r in luat if r.required and r.role not in da_ky]
            # Bỏ trùng mà GIỮ thứ tự — hai luật cùng vai thì chỉ nhắc một
            # lần, nhưng thứ tự phải theo thứ tự cấu hình.
            seen, gon = set(), []
            for v in thieu:
                if v not in seen:
                    seen.add(v); gon.append(v)
            rec.approval_missing = ', '.join(gon)
            rec.approval_ok = not gon

    def _check_approval(self):
        """Gọi từ hành động DUYỆT của chứng từ.

        Mức siết đọc từ tham số ``re_sign.approval_enforce``:
        ``off`` bỏ qua, ``warn`` ghi nhật ký rồi cho đi tiếp (mặc định),
        ``block`` chặn hẳn. Mặc định là ``warn`` có chủ đích: bật
        ``block`` ngay từ đầu trên một hệ đang chạy sẽ chặn đứng những
        chứng từ cũ vốn chưa bao giờ cần chữ ký.
        """
        muc = self.env['ir.config_parameter'].sudo().get_param(
            're_sign.approval_enforce', 'warn')
        if muc == 'off':
            return True
        for rec in self:
            if rec.approval_ok:
                continue
            thong_diep = _(
                'Chưa đủ chữ ký theo luật phê duyệt — còn thiếu: %s.'
            ) % rec.approval_missing
            if muc == 'block':
                raise UserError(thong_diep)
            if hasattr(rec, 'message_post'):
                rec.message_post(body=thong_diep)
        return True

    # ------------------------------------------------------------------
    # Tạo chữ ký — MỘT đường cho cả hộp thoại web lẫn app
    # ------------------------------------------------------------------
    def _tao_chu_ky(self, vals):
        """Ghi một chữ ký lên chứng từ này, băm nội dung ngay lúc ghi.

        Web (hộp thoại ký) và app hiện trường cùng đi qua đây, để không
        bao giờ có hai cách ký cho ra hai loại chữ ký khác nhau.
        """
        self.ensure_one()
        from odoo.addons.re_sign.models.re_signature import VAI
        Sig = self.env['re.signature']
        # IP lấy từ request, có thể không có (cron, test, gọi từ shell).
        ip = False
        try:
            from odoo.http import request as _rq
            if _rq and _rq.httprequest:
                ip = _rq.httprequest.remote_addr
        except Exception:
            ip = False
        chu_ky = Sig.create({
            'res_model': self._name,
            'res_id': self.id,
            'role': vals.get('role') or 'owner',
            'signer_name': vals.get('signer_name'),
            'signer_title': vals.get('signer_title') or False,
            'partner_id': vals.get('partner_id') or False,
            'signature': vals.get('signature'),
            'signed_ip': ip,
            'signed_on_device': vals.get('signed_on_device') or False,
            'client_key': vals.get('client_key') or False,
            'doc_hash': Sig._bam(self._sign_payload()),
        })
        if hasattr(self, 'message_post'):
            vai = dict(VAI).get(chu_ky.role, chu_ky.role)
            if vals.get('client_key'):
                body = _('%(ten)s (%(vai)s) đã ký duyệt trên app hiện '
                         'trường; người thu chữ ký: %(thu)s.',
                         ten=chu_ky.signer_name, vai=vai,
                         thu=self.env.user.name)
            else:
                body = _('%(ten)s (%(vai)s) đã ký duyệt.',
                         ten=chu_ky.signer_name, vai=vai)
            self.message_post(body=body)
        return chu_ky

    def ky_tu_hien_truong(self, vals):
        """Cửa vào cho app: ký lên chứng từ này.

        ``vals``: ``client_key``, ``seen_hash`` (``sign_hash`` app đọc
        được lúc đem biên bản cho người ký xem), ``role``, ``signer_name``,
        ``signer_title``, ``partner_id``, ``signature`` (PNG base64),
        ``signed_on_device``.

        **Không ký mù.** Ký lúc mất sóng thì giữa lúc xem và lúc chữ ký tới
        máy chủ, biên bản có thể đã bị sửa trên web. Nhận chữ ký khi đó là
        để nó bảo chứng cho nội dung người ký chưa từng thấy — nên mã băm
        lúc xem phải khớp mã băm bây giờ, lệch là từ chối.

        Trả về ``{signature_id, approval_missing, approval_ok}`` để app
        hiện còn thiếu chữ ký của vai nào.
        """
        self.ensure_one()
        vals = dict(vals or {})
        Sig = self.env['re.signature']
        khoa = vals.get('client_key')
        if khoa:
            cu = Sig.search([('client_key', '=', khoa)], limit=1)
            if cu:
                return self._ket_qua_ky(cu)
        da_xem = vals.get('seen_hash')
        if not da_xem:
            raise UserError(_(
                'Chữ ký gửi lên thiếu mốc phiên bản người ký đã xem, nên '
                'không biết người ký đã thấy nội dung nào. Mở lại biên bản '
                'trên app rồi ký lại.'))
        if da_xem != Sig._bam(self._sign_payload()):
            raise UserError(_(
                '%s đã thay đổi sau khi người ký xem trên máy. Cần mở lại, '
                'xem bản mới và ký lại.', self.display_name))
        if not vals.get('signer_name') or not vals.get('signature'):
            raise UserError(_('Chữ ký gửi lên thiếu họ tên hoặc nét ký.'))
        with khoa_trung_thi_lam_lai():
            chu_ky = self._tao_chu_ky(vals)
        return self._ket_qua_ky(chu_ky)

    def _ket_qua_ky(self, chu_ky):
        self.invalidate_recordset(
            ['signature_ids', 'approval_missing', 'approval_ok'])
        return {
            'signature_id': chu_ky.id,
            'approval_missing': self.approval_missing or '',
            'approval_ok': self.approval_ok,
        }

    # ------------------------------------------------------------------
    def action_open_sign_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Ký duyệt — %s') % self.display_name,
            'res_model': 're.sign.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_res_model': self._name,
                'default_res_id': self.id,
            },
        }

    def action_view_signatures(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Chữ ký — %s') % self.display_name,
            'res_model': 're.signature',
            'view_mode': 'list,form',
            'domain': [('res_model', '=', self._name),
                       ('res_id', '=', self.id)],
            'target': 'current',
        }

    def action_huy_chu_ky(self):
        """Huỷ toàn bộ chữ ký của chứng từ này.

        Sửa nội dung rồi ký lại là chuyện bình thường; cái không bình
        thường là để chữ ký cũ nằm lại cạnh nội dung mới.
        """
        self.ensure_one()
        if not self.signature_ids:
            raise UserError(_('Chứng từ này chưa có chữ ký nào.'))
        n = len(self.signature_ids)
        self.signature_ids.unlink()
        if hasattr(self, 'message_post'):
            self.message_post(body=_('Đã huỷ %s chữ ký.') % n)
        return True
