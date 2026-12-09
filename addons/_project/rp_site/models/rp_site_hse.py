# -*- coding: utf-8 -*-
"""HSE hiện trường: kiểm tra an toàn (checklist), toolbox meeting,
sổ sự cố/near-miss."""
from odoo import Command, _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .chong_trung import khoa_trung_thi_lam_lai


class RpSiteSafetyTemplate(models.Model):
    """Mẫu checklist an toàn — văn phòng soạn, app tải về máy.

    Bản đơn giản CÓ CHỦ ĐÍCH: một tên, một danh sách mục. Khi có bộ dựng
    biểu mẫu thì mẫu chuyển sang đó; phiếu đã làm không phụ thuộc mẫu (dòng
    được CHÉP sang phiếu lúc tạo), nên sửa hay bỏ mẫu không đụng tới phiếu
    cũ.
    """
    _name = 'rp.site.safety.template'
    _description = 'Mẫu checklist an toàn'
    _order = 'sequence, name'

    name = fields.Char(
        string='Tên mẫu', required=True,
        help='Ví dụ: Kiểm tra buổi sáng, Cẩu lắp, Làm việc trên cao.')
    sequence = fields.Integer(default=10)
    project_ids = fields.Many2many(
        're.project', 'rp_site_safety_template_project_rel',
        'template_id', 'project_id', string='Dự án áp dụng',
        help='Để trống là dùng cho mọi dự án.')
    line_ids = fields.One2many(
        'rp.site.safety.template.line', 'template_id', string='Các mục',
        copy=True)
    line_count = fields.Integer(
        string='Số mục', compute='_compute_line_count')
    active = fields.Boolean(default=True)

    @api.depends('line_ids')
    def _compute_line_count(self):
        for rec in self:
            rec.line_count = len(rec.line_ids)


class RpSiteSafetyTemplateLine(models.Model):
    _name = 'rp.site.safety.template.line'
    _description = 'Mẫu checklist an toàn — mục'
    _order = 'sequence, id'

    template_id = fields.Many2one(
        'rp.site.safety.template', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Mục kiểm tra', required=True)


class RpSiteSafetyInspection(models.Model):
    _name = 'rp.site.safety.inspection'
    _description = 'Kiểm tra an toàn lao động'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'rp.site.app.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(
        string='Số biên bản', required=True, copy=False, readonly=True,
        default=lambda self: _('Mới'))
    date = fields.Date(
        string='Ngày kiểm tra', required=True,
        default=fields.Date.context_today, tracking=True)
    project_id = fields.Many2one(
        're.project', string='Dự án', required=True, index=True)
    contract_id = fields.Many2one(
        'rp.contract', string='HĐ nhà thầu / công trường',
        domain="[('project_id', '=', project_id)]")
    contractor_id = fields.Many2one(
        related='contract_id.contractor_id', string='Nhà thầu',
        store=True, index=True)
    inspector_id = fields.Many2one(
        'res.users', string='Người kiểm tra', required=True,
        default=lambda self: self.env.user)
    template_id = fields.Many2one(
        'rp.site.safety.template', string='Mẫu checklist',
        domain="['|', ('project_ids', '=', False), "
               "('project_ids', 'in', [project_id])]",
        help='Chọn mẫu thì phiếu chép sẵn các mục của mẫu. Sửa mẫu về '
             'sau không đổi phiếu này.')
    line_ids = fields.One2many(
        'rp.site.safety.inspection.line', 'inspection_id',
        string='Nội dung kiểm tra')
    result = fields.Selection([
        ('pass', 'Đạt'),
        ('pass_note', 'Đạt — có kiến nghị'),
        ('fail', 'Không đạt'),
    ], string='Kết quả chung', tracking=True,
        help='Để trống thì lúc Hoàn tất hệ thống tự đề xuất: có mục Không '
             'đạt là Không đạt, còn lại là Đạt.')
    findings = fields.Text(
        string='Phát hiện / kiến nghị',
        help='Tồn tại về an toàn cần khắc phục — mục Không đạt có nút Tạo '
             'lỗi để theo dõi vòng đời xử lý.')
    attachment_ids = fields.Many2many('ir.attachment', string='Ảnh')
    state = fields.Selection([
        ('draft', 'Nháp'), ('done', 'Hoàn tất'),
    ], default='draft', string='Trạng thái', tracking=True, copy=False)

    _uniq_client_key = models.Constraint(
        'UNIQUE(client_key)', 'Khoá chống trùng đã được dùng.')

    @api.model
    def _dong_tu_mau(self, template):
        return [Command.create({'name': l.name, 'sequence': l.sequence})
                for l in template.line_ids]

    @api.model_create_multi
    def create(self, vals_list):
        Tpl = self.env['rp.site.safety.template']
        for vals in vals_list:
            if vals.get('name', _('Mới')) == _('Mới'):
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'rp.site.safety.inspection') or _('Mới')
            if vals.get('template_id') and not vals.get('line_ids'):
                vals['line_ids'] = self._dong_tu_mau(
                    Tpl.browse(vals['template_id']))
        return super().create(vals_list)

    @api.onchange('template_id')
    def _onchange_template_id(self):
        # Chỉ chép khi phiếu còn trống: đổi mẫu giữa chừng mà xoá dòng đã
        # chấm là mất việc của người kiểm.
        if self.template_id and not self.line_ids:
            self.line_ids = self._dong_tu_mau(self.template_id)

    @api.model
    def ghi_tu_hien_truong(self, vals):
        """Cửa vào cho app, thêm hai khoá riêng của phiếu kiểm tra.

        - Trong mỗi dòng (lệnh tạo ``(0, 0, {...})``): ``tao_loi: True``
          — mục Không đạt mà người kiểm đã bấm Tạo lỗi trên app.
        - Ở phiếu: ``hoan_tat: True`` — người kiểm đã bấm Hoàn tất.
          Còn mục chưa chấm thì hệ thống từ chối cả phiếu, đúng như trên
          web, và app hiện nguyên văn lý do ở hàng đợi.
        """
        vals = dict(vals or {})
        hoan_tat = vals.pop('hoan_tat', False)
        khoa = vals.get('client_key')
        if khoa:
            cu = self.search([('client_key', '=', khoa)], limit=1)
            if cu:
                return cu.id
        dong, tao_loi = [], []
        for cmd in vals.get('line_ids') or []:
            if (isinstance(cmd, (list, tuple)) and len(cmd) == 3
                    and cmd[0] == Command.CREATE and isinstance(cmd[2], dict)):
                d = dict(cmd[2])
                tao_loi.append(bool(d.pop('tao_loi', False)))
                dong.append(Command.create(d))
            else:
                dong.append(cmd)
        if 'line_ids' in vals:
            vals['line_ids'] = dong
        with khoa_trung_thi_lam_lai():
            rec = self.create(vals)
        # Dòng tạo theo đúng thứ tự lệnh, nên thứ tự id khớp thứ tự cờ.
        moi = rec.line_ids.sorted('id')
        for i, co in enumerate(tao_loi):
            if co and i < len(moi):
                moi[i].action_tao_loi()
        if hoan_tat:
            rec.action_done()
        return rec.id

    def action_done(self):
        for rec in self:
            chua = rec.line_ids.filtered(lambda l: not l.result)
            if chua:
                raise UserError(_(
                    'Phiếu %(so)s còn %(n)s mục chưa chấm: %(ds)s. Chấm Đạt, '
                    'Không đạt hoặc Không áp dụng cho từng mục rồi mới Hoàn '
                    'tất được.',
                    so=rec.name, n=len(chua),
                    ds='; '.join(chua.mapped('name')[:5])
                    + ('…' if len(chua) > 5 else '')))
            if not rec.result:
                co_loi = rec.line_ids.filtered(
                    lambda l: l.result == 'not_ok')
                rec.result = 'fail' if co_loi else 'pass'
        self.write({'state': 'done'})

    def action_reset_draft(self):
        self.write({'state': 'draft'})


class RpSiteSafetyInspectionLine(models.Model):
    _name = 'rp.site.safety.inspection.line'
    _description = 'Kiểm tra an toàn — dòng checklist'
    _order = 'sequence, id'

    inspection_id = fields.Many2one(
        'rp.site.safety.inspection', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char(string='Hạng mục kiểm tra', required=True)
    # KHÔNG có mặc định. Mặc định "Đạt" thì mục người kiểm bỏ sót trông
    # y hệt mục đã kiểm và đạt — đúng cái lỗi checklist sinh ra để chặn.
    result = fields.Selection([
        ('ok', 'Đạt'),
        ('not_ok', 'Không đạt'),
        ('na', 'Không áp dụng'),
    ], string='Kết quả', help='Để trống là chưa chấm.')
    note = fields.Char(string='Ghi chú')
    attachment_ids = fields.Many2many(
        'ir.attachment', 'rp_site_safety_line_attachment_rel',
        'line_id', 'attachment_id', string='Ảnh')
    punch_id = fields.Many2one(
        'rp.site.punch', string='Lỗi đã tạo', copy=False, readonly=True,
        ondelete='set null')
    client_key = fields.Char(
        string='Khoá chống trùng', copy=False, index=True, readonly=True,
        help='App dùng khoá này để gửi ảnh của mục trước khi biết id.')

    _uniq_client_key = models.Constraint(
        'UNIQUE(client_key)', 'Khoá chống trùng đã được dùng.')

    def action_tao_loi(self):
        """Mục Không đạt → một lỗi cần sửa, mang theo nội dung, ảnh,
        hợp đồng và nhà thầu. Bấm lại không tạo thêm."""
        Punch = self.env['rp.site.punch']
        for l in self:
            if l.result != 'not_ok':
                raise UserError(_(
                    'Chỉ mục Không đạt mới tạo lỗi được ("%s").', l.name))
            if l.punch_id:
                continue
            ins = l.inspection_id
            nguon = _('Từ phiếu kiểm tra an toàn %(so)s ngày %(ngay)s.',
                      so=ins.name, ngay=fields.Date.to_string(ins.date))
            l.punch_id = Punch.create({
                'name': l.name,
                'project_id': ins.project_id.id,
                'contract_id': ins.contract_id.id or False,
                'responsible_id': ins.contractor_id.id or False,
                'description': '\n'.join(p for p in (l.note, nguon) if p),
                'attachment_ids': [Command.set(l.attachment_ids.ids)],
                'safety_line_id': l.id,
                # Khoá suy từ khoá của mục: phiếu gửi lại thì lỗi cũng
                # không bị tạo lần hai.
                'client_key': ('%s:loi' % l.client_key
                               if l.client_key else False),
            })
        return True


class RpSiteToolbox(models.Model):
    _name = 'rp.site.toolbox'
    _description = 'Toolbox meeting (họp an toàn đầu giờ)'
    _inherit = ['mail.thread', 'rp.site.app.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string='Chủ đề', required=True)
    date = fields.Date(
        string='Ngày', required=True, default=fields.Date.context_today)
    project_id = fields.Many2one(
        're.project', string='Dự án', required=True, index=True)
    contract_id = fields.Many2one(
        'rp.contract', string='HĐ nhà thầu / công trường',
        domain="[('project_id', '=', project_id)]")
    presenter_id = fields.Many2one(
        'res.users', string='Người chủ trì',
        default=lambda self: self.env.user)
    contractor_id = fields.Many2one(
        'res.partner', string='Nhà thầu tham dự',
        domain=[('is_company', '=', True)])
    attendee_count = fields.Integer(string='Số người tham dự')
    notes = fields.Text(string='Nội dung phổ biến')
    attachment_ids = fields.Many2many('ir.attachment', string='Ảnh')

    _uniq_client_key = models.Constraint(
        'UNIQUE(client_key)', 'Khoá chống trùng đã được dùng.')


class RpSiteIncident(models.Model):
    _name = 'rp.site.incident'
    _description = 'Sự cố / near-miss an toàn lao động'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'rp.site.app.mixin']
    _order = 'date desc, id desc'

    code = fields.Char(
        string='Mã', required=True, copy=False, readonly=True,
        default=lambda self: _('Mới'))
    name = fields.Char(string='Sự việc', required=True, tracking=True)
    date = fields.Datetime(
        string='Thời điểm', required=True, default=fields.Datetime.now)
    project_id = fields.Many2one(
        're.project', string='Dự án', required=True, index=True)
    contract_id = fields.Many2one(
        'rp.contract', string='HĐ nhà thầu / công trường',
        domain="[('project_id', '=', project_id)]")
    contractor_id = fields.Many2one(
        related='contract_id.contractor_id', string='Nhà thầu',
        store=True, index=True)
    incident_type = fields.Selection([
        ('near_miss', 'Near-miss (suýt xảy ra)'),
        ('minor', 'Nhẹ (sơ cứu tại chỗ)'),
        ('lost_time', 'Mất ngày công (LTI)'),
        ('serious', 'Nghiêm trọng'),
    ], required=True, default='near_miss', string='Phân loại',
        tracking=True)
    location = fields.Char(string='Vị trí')
    people_involved = fields.Char(string='Người liên quan')
    description = fields.Text(string='Diễn biến')
    immediate_action = fields.Text(string='Xử lý tức thời')
    corrective_action = fields.Text(string='Hành động khắc phục/phòng ngừa')
    attachment_ids = fields.Many2many('ir.attachment', string='Ảnh')
    state = fields.Selection([
        ('reported', 'Ghi nhận'),
        ('investigating', 'Đang điều tra'),
        ('closed', 'Đóng'),
    ], default='reported', string='Trạng thái', tracking=True, copy=False)

    _uniq_client_key = models.Constraint(
        'UNIQUE(client_key)', 'Khoá chống trùng đã được dùng.')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('code', _('Mới')) == _('Mới'):
                vals['code'] = self.env['ir.sequence'].next_by_code(
                    'rp.site.incident') or _('Mới')
        recs = super().create(vals_list)
        recs._bao_nguoi_nhan()
        return recs

    def _bao_nguoi_nhan(self):
        """Mỗi người nhận cảnh báo của dự án: một việc cần làm hạn hôm nay
        + một thông báo (hộp thư hệ thống hoặc email, theo cài đặt của
        từng người).

        Việc cần làm tạo ở chế độ "cập nhật nhanh" để Odoo không gửi thêm
        thư "bạn được giao việc" — không thì mỗi người nhận hai thư cho
        cùng một sự cố.
        """
        todo = self.env.ref('mail.mail_activity_data_todo',
                            raise_if_not_found=False)
        bac_ten = dict(self._fields['incident_type'].selection)
        hom_nay = fields.Date.context_today(self)
        for rec in self:
            bac = bac_ten.get(rec.incident_type, rec.incident_type)
            nang = rec.incident_type in ('lost_time', 'serious')
            tieu_de = _('Sự cố %(bac)s: %(ten)s', bac=bac, ten=rec.name)
            if nang:
                tieu_de = tieu_de.upper()
            nhan, bo = self.env['res.users'], []
            for u in rec.project_id.hse_alert_user_ids:
                # Người không đọc được sự cố thì Odoo không cho giao việc,
                # và ném lỗi làm hỏng CẢ lượt ghi sự cố. Bỏ người đó ra và
                # ghi lại, chứ không để một cấu hình sai chặn việc báo sự
                # cố.
                try:
                    rec.with_user(u).check_access('read')
                except AccessError:
                    bo.append(u.name)
                    continue
                nhan |= u
            if not nhan:
                rec.message_post(body=_(
                    'Dự án %s chưa có người nhận cảnh báo an toàn nào đọc '
                    'được sự cố này — chưa ai được báo. Khai ở form Dự án, '
                    'thẻ "An toàn lao động".', rec.project_id.display_name))
                continue
            if todo:
                for u in nhan:
                    rec.with_context(
                        mail_activity_quick_update=True).activity_schedule(
                        activity_type_id=todo.id, summary=tieu_de[:100],
                        date_deadline=hom_nay, user_id=u.id)
            body = tieu_de
            if bo:
                body += _(' (Không báo được cho: %s — không có quyền đọc '
                          'sự cố.)', ', '.join(bo))
            rec.message_post(
                body=body, partner_ids=nhan.partner_id.ids,
                message_type='comment', subtype_xmlid='mail.mt_comment')

    def action_investigate(self):
        self.write({'state': 'investigating'})

    def action_close(self):
        self.write({'state': 'closed'})
