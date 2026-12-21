# Kütüphane Yönetim Sistemi

OOP ve Veritabanı dersi için sade bir web uygulaması (Python + Flask + SQLite).

## Dosyalar

| Dosya | Görevi |
|---|---|
| `models.py` | OOP: soyut `Member` / `Item` sınıfları; `Student`, `Academic`, `Librarian`, `Book`, `Magazine`, `EBook` |
| `database.py` | SQLite tabloları (items, members, loans, reservations) ve örnek veriler |
| `app.py` | Giriş, sayfalar ve iş kuralları (ödünç, iade, ceza, rezervasyon) |
| `templates/` | HTML sayfaları (`base.html` ortak tema, `login.html` giriş ekranı) |

## Roller ve demo hesaplar

| Rol | Kullanıcı adı | Şifre | Yetki |
|---|---|---|---|
| Kütüphaneci | `kutuphaneci` | `kutuphane123` | Materyal ve üye yönetimi, ödünç verme, iade, ceza tahsili, rezervasyon |
| Öğrenci | `elif`, `ahmet` | `elif123`, `ahmet123` | Materyalleri görür, kendi ödünçlerini izler, rezervasyon yapar |
| Akademisyen | `zeynep` | `zeynep123` | Öğrenci ile aynı, daha yüksek limit |

Giriş ekranında hesabın rolüne uygun sekme seçilmelidir.

## Kurallar

- **Ödünç süresi / limit:** Öğrenci 3 materyal, 14 gün. Akademisyen 10 materyal, 30 gün. Dergi en fazla 7 gün, e-kitap +7 gün.
- **Gecikme cezası:** gecikme günü x günlük ücret (kitap 5 TL, dergi 3 TL, e-kitap 1,5 TL). Akademisyene %20 indirim.
- **Ödenmemiş cezası olan üye** yeni ödünç alamaz.
- **Rezervasyon:** yalnızca stokta kopya kalmadığında yapılır. İade edilen kopya sıradaki ilk üyeye ayrılır (FIFO).

## Çalıştırma

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Tarayıcıda: http://127.0.0.1:5000

İlk çalıştırmada `library.db` oluşur ve örnek veriler yüklenir. Sıfırlamak için dosyayı silip yeniden başlatın.
