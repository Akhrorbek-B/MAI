# Google Play'ga chiqarish

Ilova ichidagi talablar bajarilgan: akkauntni o'chirish (ilovada va `/delete-account`), maxfiylik siyosati
(`/privacy`), foydalanish shartlari (`/terms`), AI javobidan shikoyat, chatda shikoyat va bloklash, bolalar uchun
xavfsizlik eslatmasi, Google tekshiruvchisi uchun akkaunt, release imzosi.

**To'lov.** Tariflar va jetonlar raqamli mahsulot, ularni Play'da faqat Google Play Billing orqali sotish mumkin.
Shuning uchun ilova standart holatda **hech narsa sotmaydi**: Tariflar sahifasida faqat joriy tarif, limitlar va
tariflar farqi ko'rinadi. Narx, "Tanlash", "Buyurtma berish" tugmalari, promo kod va to'lov so'rovlari yashirilgan.
Jetonlar sahifasida faqat qo'ldagi jetonlar ko'rinadi, sovg'a qilish ishlaydi. Tarif va jetonlarni admin ilovadan
tashqarida (admin panel orqali) yoqadi. Ilovada tashqi to'lovga yo'naltiruvchi matn yoki havola **bo'lmasligi shart**.

Play'dan tashqari tarqatiladigan APK uchun eski oqimni qaytarish: `--dart-define=IN_APP_SALES=true`
(bu flag bilan yig'ilgan build'ni Play'ga **yuklamang**).

## 1. Release kaliti (eng muhim)

- `android/upload-keystore.jks` va `android/key.properties` git'da yo'q. **Ikkalasini xavfsiz joyga nusxalang**
  (parol menejeri yoki shifrlangan disk). Yo'qolsa, upload kalitini faqat Google support orqali almashtirish mumkin.
- Play Console'da **Play App Signing** yoqilgan bo'ladi: Google o'z kaliti bilan imzolaydi, biz esa upload kalit bilan yuklaymiz.

## 2. Build

```bash
flutter build appbundle --release \
  --dart-define=API_BASE_URL=https://<server>/api/v1 \
  --dart-define=GOOGLE_SERVER_CLIENT_ID=<web-client-id>.apps.googleusercontent.com
# natija: build/app/outputs/bundle/release/app-release.aab
```

Har yangi yuklashda `pubspec.yaml` dagi `version` raqamini oshiring (`+` dan keyingi build raqami ham).

Tekshiring: `API_BASE_URL` albatta `https://` bilan bo'lsin (bermasangiz ilova emulyator manziliga ulanadi va
tekshiruvchi bo'sh/ishlamaydigan ilovani ko'radi). `IN_APP_SALES` **bermang**. `key.properties` bo'lmasa build
debug kalit bilan imzolanadi va Play uni qabul qilmaydi.

## 3. Google orqali kirish

Google Cloud → Credentials → Android OAuth client (`uz.mentorai.mentor_ai`) ga SHA-1 qo'shing:
- upload kalit: `keytool -list -v -keystore android/upload-keystore.jks` (parol — `key.properties` da);
- Play App Signing kaliti: Play Console → Test and release → App integrity → App signing key certificate → SHA-1.

OAuth consent screen holatini **In production** ga o'tkazing (Testing holatida faqat test foydalanuvchilar kira oladi).

## 4. Server `.env`

```
REVIEW_ACCOUNTS=play-teacher@mentorai.uz=<6 xonali kod>,play-student@mentorai.uz=<6 xonali kod>
SUPPORT_EMAIL=<aloqa emaili>
```

Bu manzillarga kod yuborilmaydi, doimiy kod ishlaydi. Ikkala akkauntni bir marta ro'yxatdan o'tkazing:
o'qituvchida guruh va 1–2 ta tekshirilgan vazifa, o'quvchi shu guruhda bo'lsin (tekshiruvchi bo'sh ilovani ko'rmasin).

## 5. Play Console anketalari

**App access** → All or some functionality is restricted:
> Bosh ekranda "Akkauntingiz bormi? Kirish" → email `play-teacher@mentorai.uz` → kod `<kod>`.
> O'quvchi sifatida: `play-student@mentorai.uz`, kod `<kod>`.

**Ads**: No.

**Content rating (IARC)**: kategoriya — Reference, News or Educational. Foydalanuvchilar o'zaro yozisha oladi — **Yes**
(ustoz ↔ o'quvchi chati). Joylashuvni ulashish — No.

**Target audience**: o'quvchilar maktab yoshida, shuning uchun 9–12, 13–15, 16–17 va 18+ (o'qituvchilar) belgilanadi.
13 yoshdan kichiklar kiritilgani uchun **Families policy** amal qiladi. Ilovada reklama, reklama ID yoki joylashuv yo'q,
chat faqat o'z ustozi bilan, birinchi ochilishda xavfsizlik eslatmasi chiqadi, bloklash va shikoyat ishlaydi.

**Data safety** (hamma ma'lumot HTTPS bilan shifrlanadi; o'chirish — ilovada va `https://<server>/delete-account`):

| Ma'lumot turi | Yig'iladi | Ixtiyoriy? | Maqsad |
|---|---|---|---|
| Name | Ha | Yo'q | App functionality, Account management |
| Email address | Ha | Ha (telefon o'rniga) | Account management |
| Phone number | Ha | Ha (email o'rniga) | Account management |
| Other info (tug'ilgan sana, jins) | Ha | Yo'q (o'quvchi) | App functionality |
| Photos | Ha | Ha | App functionality (avatar, ish rasmlari) |
| Files and docs | Ha | Ha | App functionality (PDF kitob, vazifa) |
| Other in-app messages | Ha | Ha | App functionality (chat, murojaat) |
| Other user-generated content | Ha | Yo'q | App functionality (javoblar, baholar) |

"Shared" ustuni — **Yo'q**. OpenAI va Google (Gemini) ma'lumotni bizning nomimizdan qayta ishlaydi (service provider),
Google qoidasi bo'yicha bu "sharing" hisoblanmaydi. Ular `/privacy` sahifasida baribir ochiq yozilgan.

**Privacy policy URL**: `https://<server>/privacy`

## 6. Yopiq test (shaxsiy developer akkaunt)

2023-yil 13-noyabrdan keyin ochilgan shaxsiy akkauntda production'dan oldin **kamida 12 tester, 14 kun uzluksiz**
yopiq test (closed testing) talab qilinadi. Testerlar Google Groups yoki email ro'yxati orqali qo'shiladi.

## 7. Listing

- **Nomi** (30 belgigacha): `Mentor AI: uy vazifa tekshiruvi`
- **Qisqa tavsif** (80 belgigacha): `Uy vazifasini AI tekshiradi: ustoz vaqt tejaydi, o‘quvchi xatosini tushunadi`
- **Kategoriya**: Education. **Aloqa emaili**: majburiy.
- **Grafika**: ikonka 512×512 PNG, feature graphic 1024×500, kamida 2 ta (tavsiya 4–8 ta) telefon skrinshoti.
- **To'liq tavsif** (4000 belgigacha) — namuna:

> Mentor AI — o‘qituvchi va o‘quvchi uchun uy vazifasi platformasi. O‘qituvchi guruh ochadi, kitobdan yoki rasmdan
> vazifa beradi; o‘quvchi daftaridagi yechimni rasmga olib yuboradi; sun’iy intellekt har bir misolni tekshirib,
> baho va izoh tayyorlaydi. Yakuniy bahoni o‘qituvchi tasdiqlaydi.
>
> O‘qituvchi uchun: guruhlar va QR orqali qo‘shilish, AI tekshiruv, tekshirish navbati, guruh hisobotlari (PDF/Excel),
> AI yordamchi — “kim orqada qolyapti?” kabi savollarga haqiqiy ma’lumot asosida javob.
>
> O‘quvchi uchun: vazifalar va muddatlar, har bir misol bo‘yicha natija, “Nega?” — xatoni sodda tilda tushuntirish,
> XP, nishonlar va guruh reytingi, ustoz bilan chat.
>
> Xavfsizlik: reklama yo‘q, o‘quvchi faqat o‘z ustozi bilan yozisha oladi, har qanday xabar yoki AI javobi ustidan
> shikoyat qilish mumkin.

## 8. Qolgan ishlar

- `mentorai.uz/join/...` havolalari ilovada ochilishi uchun domenda `/.well-known/assetlinks.json` (Play App Signing
  SHA-256 bilan) bo'lishi kerak. Domen bo'lmasa, havolalar brauzerda ochiladi (chiqarishga to'sqinlik qilmaydi).
- O'zbekistonning "Shaxsga doir ma'lumotlar to'g'risida"gi qonuni fuqarolar ma'lumotini O'zbekiston hududidagi serverda
  saqlashni talab qiladi. Server joylashuvini yurist bilan tekshiring.
- `/privacy` va `/terms` matnlarini (`backend/app/legal/`) yurist ko'rib chiqsin.
