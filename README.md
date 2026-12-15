# PCL Face Register & Verify (FastAPI + MySQL + DeepFace)

Admin login karta hai, player ko **naam + phone + live photo** se register karta hai, aur ground par **ID daalkar live photo se verify** karta hai.

## Kya karta hai

| Page | Kaam |
|---|---|
| `/login` | Admin login |
| `/register` | Player register: naam, phone, live camera photo. Save hota hai: details, face data (encrypted), photo |
| `/player-verify` | Verify: player ID daalte hi details + registered photo aate hain. Live photo lo, app batati hai same person hai ya nahi. ID khali chhodo to sab mein se dhundhti hai |
| `/players` | Sab registered players ki list; admin yahan se player delete kar sakta hai |
| `/player-register` | Player khud register kare (bina login) |

Sirf live camera se photo li ja sakti hai (upload ka option nahi). Frame mein kai chehre hon to sabse bada (camera ke paas wala) chehra check hota hai (`FACE_PICK_LARGEST`).

## Folder structure
```
app/        main.py (routes), engine.py (face), security.py, db.py, config.py, logic.py (audit), cli.py
templates/  base, _icons (SVG icon set), login, register, match, players, message
static/     css/face.css (navy + gold theme of corporateworldcup.com), img/logo.png (Corporate World Cup logo),
            fonts/ (Anton, Oswald, Inter, self-hosted), js/common.js, face-capture.js, simple.js, players.js
sql/        schema.sql (tables), test_photos.sql (photo table)
certs/      local HTTPS certificate (git mein mat daalo)
.env        secrets + settings (git mein mat daalo)

Machine par bante hain (git mein nahi jaate, .gitignore mein hain):
.python/    is project ka apna Python 3.11 (global install nahi)
venv/       saare packages, .python se bana
models/     face model files (DeepFace yahin rakhta hai, .env mein DEEPFACE_HOME)
```

## Setup

Kuch bhi global install nahi hota: Python `.python/` mein, packages `venv/` mein, face models `models/` mein.

```bash
# Python 3.11 ko .python/ mein rakho (koi bhi 3.11 chalega, jaise python.org ka standalone build), phir:
.python/<python-3.11-folder>/bin/python3.11 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
```
1. Database (XAMPP ka MySQL start karo), phir:
   `/Applications/XAMPP/xamppfiles/bin/mysql -uroot -e "CREATE DATABASE face CHARACTER SET utf8mb4"`
   `players` table banao: `id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100), phone VARCHAR(20)`, phir `sql/schema.sql` aur `sql/test_photos.sql` chalao.
2. `.env` mein secrets aur DB details bharo (DB_*, FACE_ENC_KEY, SESSION_SECRET, DEEPFACE_HOME=<project>/models).
3. Admin banao: `./venv/bin/python -m app.cli create-staff --role admin --username boss`

## Chalana

```bash
# PC par:
./venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
# Phone se (same Wi-Fi), HTTPS ke saath (camera ke liye zaroori):
./venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --ssl-keyfile certs/key.pem --ssl-certfile certs/cert.pem
```
Face models pehle se `models/` mein na hon to pehli baar download hote hain (~15 minute). Phone par `https://<PC-IP>:8000/login` kholo, certificate warning par **Advanced -> Proceed**.

## Zaroori `.env` settings
- `FACE_COSINE_VERIFY=0.60`: match threshold (test value; asli use ke liye apne logon par calibrate karo).
- `FACE_PICK_LARGEST=true`: kai chehre hon to sabse bada lo.
- `AUTH_DISABLED=false`: `true` karoge to login nahi lagega (sirf test; Wi-Fi par sab khol sakte hain).

## Dhyan rakho
- Face match akela proof nahi. Organizer ko player ke saath hona chahiye.
- Photo `test_photos` table mein seedhi (bina encryption) save hoti hai; face data encrypted hai. Consent lena aapki zimmedari hai.
- Anti-spoof (photo ki photo) pakadne ki guarantee nahi.
