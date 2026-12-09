# -*- coding: utf-8 -*-
"""Hai lượt gửi CÙNG một khoá chống trùng tới máy chủ cùng lúc.

Chuyện thường ngoài công trường: app chờ 15 giây không thấy trả lời thì
coi là mất sóng và lát nữa gửi lại, trong khi lượt cũ vẫn đang nằm trên
máy chủ (đường truyền chậm, máy chủ đang bận). Hai lượt cùng tìm khoá,
cùng không thấy — lượt kia chưa ghi xong — rồi cùng tạo. Lượt về sau vấp
ràng buộc UNIQUE và trả về "Khoá chống trùng đã được dùng": app đánh dấu
"bị từ chối" cho một thao tác thật ra ĐÃ LÊN, người dùng hoảng.

Cách gỡ: đụng đúng ràng buộc khoá chống trùng thì ném ``ConcurrencyError``.
Odoo coi đó là va chạm giữa hai giao dịch: huỷ cả lượt, chờ một chút rồi
chạy lại từ đầu bằng giao dịch mới — lúc đó lượt kia đã ghi xong, bước
"tìm khoá cũ" thấy nó và trả về đúng id cũ.

Chép một bản giống hệt ở ``re_sign/models/re_signable.py``: ``rp_site``
không phụ thuộc ``re_sign`` và ngược lại.
"""
from contextlib import contextmanager

from psycopg2 import IntegrityError

from odoo.exceptions import ConcurrencyError


@contextmanager
def khoa_trung_thi_lam_lai(cot='client_key'):
    """Bọc lệnh tạo bản ghi có khoá chống trùng ``cot``."""
    try:
        yield
    except IntegrityError as e:
        rang_buoc = getattr(getattr(e, 'diag', None), 'constraint_name', '') or ''
        if cot in rang_buoc:
            raise ConcurrencyError(
                'Khoá chống trùng %s đang được một lượt gửi khác ghi — chạy '
                'lại để lấy bản ghi của lượt đó.' % rang_buoc) from e
        raise
