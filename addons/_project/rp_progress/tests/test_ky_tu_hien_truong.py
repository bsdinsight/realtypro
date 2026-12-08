# -*- coding: utf-8 -*-
"""Ký biên bản nghiệm thu từ app hiện trường — không ký mù, không ký trùng."""
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .test_acceptance import TestProgressAcceptance

PNG = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhf'
       'DwAChwGA60e6kgAAAABJRU5ErkJggg==')


@tagged('post_install', '-at_install', 'rp_progress')
class TestKyTuHienTruong(TestProgressAcceptance):

    def _bb_de_xuat(self):
        acc = self._create_acceptance(lines=[{'qty': 10.0}, {'qty': 5.0}])
        acc.action_propose()
        return acc

    def _ky(self, acc, khoa, vai, da_xem):
        return acc.ky_tu_hien_truong({
            'client_key': khoa, 'seen_hash': da_xem, 'role': vai,
            'signer_name': 'Người ký %s' % vai, 'signer_title': 'Đại diện',
            'signature': PNG, 'signed_on_device': '2026-12-08 01:30:00'})

    # Bản trước băm cả trạng thái nên test này đỏ: ký lúc Đã đề xuất rồi
    # bấm Duyệt là mọi chữ ký báo "đã sửa sau khi ký".
    def test_duyet_sau_khi_ky_khong_lam_vo_chu_ky(self):
        acc = self._bb_de_xuat()
        self._ky(acc, 'k1', 'contractor', acc.sign_hash)
        acc.action_approve()
        self.assertEqual(acc.state, 'approved')
        self.assertTrue(all(acc.signature_ids.mapped('is_valid')))

    def test_ky_tu_app_qua_cung_duong_voi_web(self):
        acc = self._bb_de_xuat()
        kq = self._ky(acc, 'k2', 'contractor', acc.sign_hash)
        sig = self.env['re.signature'].browse(kq['signature_id'])
        self.assertTrue(sig.is_valid)
        self.assertEqual(sig.signed_uid, self.env.user,
                         'Người đăng nhập máy là người thu chữ ký.')
        self.assertEqual(str(sig.signed_on_device), '2026-12-08 01:30:00')
        self.assertTrue(any('app hiện trường' in (m.body or '')
                            for m in acc.message_ids))

    def test_gui_lai_khong_ky_trung(self):
        acc = self._bb_de_xuat()
        h = acc.sign_hash
        a = self._ky(acc, 'k3', 'owner', h)
        b = self._ky(acc, 'k3', 'owner', h)
        self.assertEqual(a['signature_id'], b['signature_id'])
        self.assertEqual(len(acc.signature_ids), 1)

    def test_bien_ban_doi_sau_khi_xem_thi_tu_choi(self):
        acc = self._bb_de_xuat()
        da_xem = acc.sign_hash
        # Trong lúc máy còn chờ sóng, ai đó sửa khối lượng trên web.
        acc.line_ids[0].quantity_this_period = 11.0
        with self.assertRaises(UserError):
            self._ky(acc, 'k4', 'supervisor', da_xem)
        self.assertFalse(acc.signature_ids)

    def test_thieu_moc_da_xem_thi_tu_choi(self):
        acc = self._bb_de_xuat()
        with self.assertRaises(UserError):
            self._ky(acc, 'k5', 'owner', False)

    def test_tra_ve_vai_con_thieu(self):
        acc = self._bb_de_xuat()
        Rule = self.env['re.approval.rule']
        model = self.env['ir.model']._get('rp.progress.acceptance')
        for vai in ('contractor', 'owner'):
            Rule.create({'name': 'Phải ký: %s' % vai, 'role': vai,
                         'res_model_id': model.id})
        kq = self._ky(acc, 'k6', 'contractor', acc.sign_hash)
        self.assertFalse(kq['approval_ok'])
        self.assertIn('Chủ đầu tư', kq['approval_missing'])
        kq = self._ky(acc, 'k7', 'owner', acc.sign_hash)
        self.assertTrue(kq['approval_ok'])
