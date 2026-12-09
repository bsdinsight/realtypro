# -*- coding: utf-8 -*-
"""Cửa vào cho app hiện trường: chống trùng, checklist, sự cố, ảnh.

Mỗi phép thử ứng với một điều trang giải pháp đã hứa (Cây tài liệu, trang
"App hiện trường — an toàn, ảnh và ký nghiệm thu trên dữ liệu thật").
"""
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import ConcurrencyError, UserError
from odoo.tests.common import TransactionCase, new_test_user, tagged

# Ảnh 1×1 điểm ảnh — đủ để Odoo nhận là ảnh.
PNG = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhf'
       'DwAChwGA60e6kgAAAABJRU5ErkJggg==')


@tagged('post_install', '-at_install', 'rp_site')
class TestAppHienTruong(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['re.project'].create({
            'name': 'DA thử app', 'code': 'DA-APP',
            'development_type': 'high_rise'})
        cls.contractor = cls.env['res.partner'].create({
            'name': 'NT thử app', 'is_company': True})
        tender = cls.env['rp.tender.package'].create({
            'name': 'Gói thử app', 'code': 'GT-APP',
            'project_id': cls.project.id})
        cls.contract = cls.env['rp.contract'].create({
            'name': 'HĐ-APP-01', 'project_id': cls.project.id,
            'tender_package_id': tender.id,
            'contractor_id': cls.contractor.id,
            'contract_value_pretax': 1_000_000.0})
        cls.chi_huy = new_test_user(
            cls.env, login='ht_chi_huy', name='Chỉ huy trưởng thử',
            groups='base.group_user,re_base.group_re_user')
        cls.ky_su = new_test_user(
            cls.env, login='ht_ky_su', name='Kỹ sư hiện trường thử',
            groups='base.group_user,re_base.group_re_user')
        cls.tpl = cls.env['rp.site.safety.template'].create({
            'name': 'Kiểm tra buổi sáng',
            'line_ids': [Command.create({'name': 'Lan can', 'sequence': 1}),
                         Command.create({'name': 'Dây an toàn', 'sequence': 2}),
                         Command.create({'name': 'Bình chữa cháy',
                                         'sequence': 3})]})

    def _ins_vals(self, khoa, **them):
        v = {'client_key': khoa, 'project_id': self.project.id,
             'contract_id': self.contract.id, 'template_id': self.tpl.id}
        v.update(them)
        return v

    # ------------------------------------------------------------------
    # Chống trùng
    # ------------------------------------------------------------------
    def test_gui_lai_khong_tao_trung(self):
        for model, vals in (
            ('rp.site.toolbox', {'name': 'Làm việc trên cao',
                                 'project_id': self.project.id,
                                 'attendee_count': 12}),
            ('rp.site.incident', {'name': 'Rơi cờ lê',
                                  'project_id': self.project.id}),
            ('rp.site.safety.inspection', self._ins_vals('x')),
        ):
            M = self.env[model].with_user(self.ky_su)
            khoa = 'k-%s' % model
            vals = dict(vals, client_key=khoa)
            a = M.ghi_tu_hien_truong(vals)
            b = M.ghi_tu_hien_truong(vals)
            self.assertEqual(a, b, model)
            self.assertEqual(
                self.env[model].search_count([('client_key', '=', khoa)]),
                1, model)

    def test_hai_luot_cung_khoa_cung_luc_thi_chay_lai(self):
        """Lượt gửi lại tới khi lượt cũ chưa ghi xong: bước tìm khoá không
        thấy gì, tạo thì vấp UNIQUE. Phải ra ``ConcurrencyError`` (Odoo tự
        chạy lại cả lượt, lúc đó tìm thấy bản ghi cũ) chứ không phải lỗi
        "khoá đã được dùng" mà app sẽ hiện là bị từ chối."""
        M = self.env['rp.site.toolbox'].with_user(self.ky_su)
        vals = {'name': 'Hai lượt', 'project_id': self.project.id,
                'client_key': 'k-hai-luot'}
        M.ghi_tu_hien_truong(vals)
        goc = type(M).search

        def chua_thay(rs, domain, *a, **k):
            # Giả lập lượt kia chưa ghi xong: tìm theo khoá thì không thấy.
            if domain and domain[0][0] == 'client_key':
                return rs.browse()
            return goc(rs, domain, *a, **k)

        with patch.object(type(M), 'search', chua_thay):
            with self.assertRaises(ConcurrencyError), self.env.cr.savepoint():
                M.ghi_tu_hien_truong(vals)
        # Lỗi khác không phải khoá chống trùng thì vẫn để nguyên.
        with self.assertRaises(Exception) as loi, self.env.cr.savepoint():
            M.ghi_tu_hien_truong({'name': 'Thiếu dự án',
                                  'client_key': 'k-thieu-du-an',
                                  'project_id': False})
        self.assertNotIsInstance(loi.exception, ConcurrencyError)

    # ------------------------------------------------------------------
    # Checklist
    # ------------------------------------------------------------------
    def test_mau_chep_dong_va_chua_cham_thi_khong_hoan_tat(self):
        ins = self.env['rp.site.safety.inspection'].create(
            self._ins_vals(False))
        self.assertEqual(ins.line_ids.mapped('name'),
                         ['Lan can', 'Dây an toàn', 'Bình chữa cháy'])
        self.assertFalse(any(ins.line_ids.mapped('result')),
                         'Mục mới chép từ mẫu phải là CHƯA CHẤM.')
        with self.assertRaises(UserError):
            ins.action_done()
        ins.line_ids.write({'result': 'ok'})
        ins.action_done()
        self.assertEqual(ins.state, 'done')
        self.assertEqual(ins.result, 'pass')

    def test_ket_luan_tu_de_xuat_khong_dat(self):
        ins = self.env['rp.site.safety.inspection'].create(
            self._ins_vals(False))
        ins.line_ids.write({'result': 'ok'})
        ins.line_ids[1].result = 'not_ok'
        ins.action_done()
        self.assertEqual(ins.result, 'fail')

    def test_ket_luan_nguoi_kiem_chon_thi_giu(self):
        ins = self.env['rp.site.safety.inspection'].create(
            self._ins_vals(False, result='pass_note'))
        ins.line_ids.write({'result': 'ok'})
        ins.line_ids[0].result = 'not_ok'
        ins.action_done()
        self.assertEqual(ins.result, 'pass_note')

    def test_app_tao_loi_tu_muc_khong_dat(self):
        M = self.env['rp.site.safety.inspection'].with_user(self.ky_su)
        vals = self._ins_vals('phieu-1', hoan_tat=True, line_ids=[
            Command.create({'name': 'Lan can', 'result': 'ok',
                            'client_key': 'phieu-1:1'}),
            Command.create({'name': 'Dây an toàn', 'result': 'not_ok',
                            'note': 'Hai công nhân không móc dây',
                            'client_key': 'phieu-1:2', 'tao_loi': True}),
            Command.create({'name': 'Bình chữa cháy', 'result': 'na',
                            'client_key': 'phieu-1:3'}),
        ])
        ins = M.browse(M.ghi_tu_hien_truong(dict(vals)))
        self.assertEqual(len(ins.line_ids), 3,
                         'Có dòng gửi kèm thì KHÔNG chép thêm từ mẫu.')
        self.assertEqual(ins.state, 'done')
        self.assertEqual(ins.result, 'fail')
        loi = ins.line_ids.filtered(lambda l: l.result == 'not_ok').punch_id
        self.assertTrue(loi)
        self.assertEqual(loi.safety_inspection_id, ins)
        self.assertEqual(loi.contract_id, self.contract)
        self.assertEqual(loi.responsible_id, self.contractor)
        self.assertIn('Hai công nhân', loi.description)
        self.assertIn(ins.name, loi.description)
        # Gửi lại cả phiếu: không thêm phiếu, không thêm lỗi.
        M.ghi_tu_hien_truong(dict(vals))
        self.assertEqual(self.env['rp.site.punch'].search_count(
            [('safety_inspection_id', '=', ins.id)]), 1)

    def test_app_hoan_tat_khi_con_muc_chua_cham_bi_tu_choi(self):
        M = self.env['rp.site.safety.inspection'].with_user(self.ky_su)
        with self.assertRaises(UserError):
            M.ghi_tu_hien_truong(self._ins_vals('phieu-2', hoan_tat=True))

    def test_tao_loi_chi_cho_muc_khong_dat(self):
        ins = self.env['rp.site.safety.inspection'].create(
            self._ins_vals(False))
        ins.line_ids[0].result = 'ok'
        with self.assertRaises(UserError):
            ins.line_ids[0].action_tao_loi()

    # ------------------------------------------------------------------
    # Sự cố
    # ------------------------------------------------------------------
    def test_su_co_bao_nguoi_nhan(self):
        self.project.hse_alert_user_ids = self.chi_huy
        inc = self.env['rp.site.incident'].with_user(
            self.ky_su).ghi_tu_hien_truong({
                'client_key': 'sc-1', 'name': 'Ngã giàn giáo',
                'project_id': self.project.id,
                'contract_id': self.contract.id,
                'incident_type': 'lost_time'})
        inc = self.env['rp.site.incident'].browse(inc)
        act = inc.activity_ids
        self.assertEqual(act.user_id, self.chi_huy)
        self.assertEqual(act.date_deadline, fields.Date.context_today(inc))
        self.assertIn('MẤT NGÀY CÔNG', act.summary)
        msg = inc.message_ids.filtered(
            lambda m: self.chi_huy.partner_id in m.partner_ids)
        self.assertTrue(msg, 'Người nhận phải được gắn vào thông báo.')
        # Gửi lại: không thêm việc cần làm.
        self.env['rp.site.incident'].with_user(self.ky_su).ghi_tu_hien_truong(
            {'client_key': 'sc-1', 'name': 'Ngã giàn giáo',
             'project_id': self.project.id})
        self.assertEqual(len(inc.activity_ids), 1)

    def test_su_co_chua_khai_nguoi_nhan_thi_noi_ro(self):
        self.project.hse_alert_user_ids = False
        inc = self.env['rp.site.incident'].create({
            'name': 'Suýt rơi vật', 'project_id': self.project.id})
        self.assertFalse(inc.activity_ids)
        self.assertTrue(any('chưa ai được báo' in (m.body or '')
                            for m in inc.message_ids))

    def test_su_co_bo_qua_nguoi_khong_doc_duoc(self):
        portal = new_test_user(self.env, login='ht_portal',
                               groups='base.group_portal')
        self.project.hse_alert_user_ids = self.chi_huy | portal
        inc = self.env['rp.site.incident'].create({
            'name': 'Điện giật nhẹ', 'project_id': self.project.id,
            'incident_type': 'minor'})
        self.assertEqual(inc.activity_ids.user_id, self.chi_huy)
        self.assertTrue(any(portal.name in (m.body or '')
                            for m in inc.message_ids))

    # ------------------------------------------------------------------
    # Ảnh
    # ------------------------------------------------------------------
    def test_anh_vao_loi_tao_tu_app_theo_khoa(self):
        Att = self.env['ir.attachment'].with_user(self.ky_su)
        pid = self.env['rp.site.punch'].with_user(
            self.ky_su).ghi_tu_hien_truong({
                'client_key': 'loi-9', 'name': 'Nứt tường',
                'project_id': self.project.id})
        v = {'client_key': 'anh-1', 'name': 'a.png', 'datas': PNG,
             'mimetype': 'image/png', 'res_model': 'rp.site.punch',
             'target_key': 'loi-9', 'description': 'Móng · 08:15'}
        a = Att.anh_tu_hien_truong(dict(v))
        b = Att.anh_tu_hien_truong(dict(v))
        self.assertEqual(a, b)
        loi = self.env['rp.site.punch'].browse(pid)
        self.assertEqual(loi.attachment_ids.ids, [a])

    def test_anh_tu_nut_camera_vao_nhat_ky_cua_ngay(self):
        Att = self.env['ir.attachment'].with_user(self.ky_su)
        ngay = '2026-12-08'
        dich = {'project_id': self.project.id,
                'contract_id': self.contract.id, 'date': ngay}
        for i in (1, 2):
            Att.anh_tu_hien_truong({
                'client_key': 'cam-%s' % i, 'name': 'c%s.png' % i,
                'datas': PNG, 'res_model': 'rp.site.diary',
                'nhat_ky': dict(dich)})
        nk = self.env['rp.site.diary'].search([
            ('project_id', '=', self.project.id),
            ('contract_id', '=', self.contract.id), ('date', '=', ngay)])
        self.assertEqual(len(nk), 1, 'Hai ảnh cùng ngày: MỘT nhật ký.')
        self.assertEqual(nk.state, 'draft')
        self.assertEqual(len(nk.attachment_ids), 2)

    def test_anh_cua_muc_da_sinh_loi_theo_sang_loi(self):
        M = self.env['rp.site.safety.inspection'].with_user(self.ky_su)
        M.ghi_tu_hien_truong(self._ins_vals('phieu-3', line_ids=[
            Command.create({'name': 'Lan can', 'result': 'not_ok',
                            'client_key': 'phieu-3:1', 'tao_loi': True})]))
        a = self.env['ir.attachment'].with_user(
            self.ky_su).anh_tu_hien_truong({
                'client_key': 'anh-dong', 'name': 'l.png', 'datas': PNG,
                'res_model': 'rp.site.safety.inspection.line',
                'target_key': 'phieu-3:1'})
        dong = self.env['rp.site.safety.inspection.line'].search(
            [('client_key', '=', 'phieu-3:1')])
        self.assertIn(a, dong.attachment_ids.ids)
        self.assertIn(a, dong.punch_id.attachment_ids.ids)

    def test_anh_khong_noi_dich_bi_tu_choi(self):
        Att = self.env['ir.attachment'].with_user(self.ky_su)
        with self.assertRaises(UserError):
            Att.anh_tu_hien_truong({'client_key': 'x', 'datas': PNG,
                                    'res_model': 'res.partner', 'res_id': 1})
        with self.assertRaises(UserError):
            Att.anh_tu_hien_truong({'client_key': 'y', 'datas': PNG,
                                    'res_model': 'rp.site.punch',
                                    'target_key': 'chua-co'})
