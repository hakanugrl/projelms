"""OOP katmanı: soyut sınıflar, kalıtım ve polimorfizm."""
from abc import ABC, abstractmethod


class LibraryError(Exception):
    """İş kuralı ihlallerinde fırlatılır; mesaj kullanıcıya gösterilir."""


# ---------------------------------------------------------------- Üyeler
class Member(ABC):
    label = ""
    is_staff = False  # kütüphaneci yetkisi (üye/materyal yönetimi)

    def __init__(self, id, name, email):
        self.id = id
        self.name = name
        self.email = email

    @property
    @abstractmethod
    def max_loans(self):
        """Aynı anda ödünç alınabilecek en fazla materyal sayısı."""

    @property
    @abstractmethod
    def loan_days(self):
        """Standart ödünç süresi (gün)."""

    @property
    @abstractmethod
    def fee_discount(self):
        """Gecikme cezasında indirim oranı (0.0 - 1.0)."""


class Student(Member):
    label = "Öğrenci"
    max_loans = 3
    loan_days = 14
    fee_discount = 0.0


class Academic(Member):
    label = "Akademisyen"
    max_loans = 10
    loan_days = 30
    fee_discount = 0.20


class Librarian(Member):
    """Personel: her şeyi yönetir, kendisi ödünç almaz."""
    label = "Kütüphaneci"
    is_staff = True
    max_loans = 0
    loan_days = 0
    fee_discount = 0.0


# ------------------------------------------------------------- Materyaller
class Item(ABC):
    label = ""
    extra_label = ""  # "extra" alanının anlamı (sayfa sayısı, sayı no, format)

    def __init__(self, id, title, author, copies, extra=""):
        self.id = id
        self.title = title
        self.author = author
        self.copies = copies
        self.extra = extra

    @property
    @abstractmethod
    def daily_fee(self):
        """Günlük gecikme cezası (TL)."""

    @abstractmethod
    def loan_days(self, member):
        """Ödünç süresi materyal türüne ve üyeye göre değişir (polimorfizm)."""

    def late_fee(self, overdue_days, member):
        if overdue_days <= 0:
            return 0.0
        return round(overdue_days * self.daily_fee * (1 - member.fee_discount), 2)


class Book(Item):
    label = "Kitap"
    extra_label = "Sayfa sayısı"
    daily_fee = 5.0

    def loan_days(self, member):
        return member.loan_days


class Magazine(Item):
    label = "Dergi"
    extra_label = "Sayı no"
    daily_fee = 3.0

    def loan_days(self, member):
        return min(member.loan_days, 7)  # dergiler en fazla 7 gün


class EBook(Item):
    label = "E-Kitap"
    extra_label = "Format (PDF/EPUB)"
    daily_fee = 1.5

    def loan_days(self, member):
        return member.loan_days + 7  # e-kitaplarda 7 gün ek süre


MEMBER_TYPES = {"student": Student, "librarian": Librarian, "academic": Academic}
ITEM_TYPES = {"book": Book, "magazine": Magazine, "ebook": EBook}


def make_member(member_type, id, name, email):
    """Fabrika: veritabanındaki türe göre doğru alt sınıfı üretir."""
    return MEMBER_TYPES[member_type](id, name, email)


def make_item(item_type, id, title, author, copies, extra=""):
    return ITEM_TYPES[item_type](id, title, author, copies, extra)
