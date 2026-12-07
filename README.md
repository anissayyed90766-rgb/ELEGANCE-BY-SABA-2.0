# Elegance By Saba (Vercel + Neon, 100% free)

Flask store + admin panel. **Data kabhi reset nahi hota** - sab kuch (products, orders, customers, theme, popup, pictures)
Neon Postgres database me save hota hai.

## Folder structure
* `pages/`  - HTML pages (Flask inhe render karta hai: theme, Google/SEO tags yahin inject hote hain)
* `public/` - css, js, images, `google0968e13447db56e9.html` (Search Console verification file)
* `app.py`, `database.py` - server + database

## 1. Free database banao (Neon)
1. https://neon.tech -> sign up (card nahi chahiye) -> New Project.
2. **Connection string** copy karo (`postgresql://...?sslmode=require`), "Pooled connection" wali.

## 2. GitHub par daalo
Is folder ko GitHub repo me push karo (`.secret_key` / `store.db` mat daalo - `.gitignore` handle karta hai).

## 3. Vercel par deploy
Vercel -> Add New Project -> repo import (Framework: Other / Flask auto-detect). **Environment Variables:**

| Name | Value |
|---|---|
| `DATABASE_URL` | Neon connection string  **(ZAROORI - iske bina data temporary rahega)** |
| `SECRET_KEY` | lamba random text (32+ chars) |
| `ADMIN_USERNAME` | admin ka naam (pehli baar) |
| `ADMIN_PASSWORD` | admin ka password (pehli baar, 8+ chars) |
| `ADMIN_RECOVERY_KEY` | 12+ char secret - password bhoolne par reset ke liye |

Deploy ke baad admin: `https://aapka-site.vercel.app/admin.html`
Admin -> **Data Safety** me green "Permanent storage" dikhna chahiye. Agar lal "TEMPORARY" dikhe to `DATABASE_URL` set karke Redeploy karo.

## Admin panel - sab kuch yahin se edit hota hai
* **Site Content** - hero text, announcement bar, footer, contact, social links.
* **Theme & Background** - main colour, heading/text font, card roundness, background (plain colour / gradient / **apni picture**),
  **blur slider (0 = bilkul clear, 40 = bahut blur)**, picture ke upar colour wash, frosted-glass header/cards, ready presets, live preview,
  aur advanced users ke liye extra CSS.
* **Offer Popup** - headline, message, banner picture, coupon code (Copy button), button + link, kitne second baad khule,
  kitni baar dikhe (visit/din/ek baar/hamesha), end date. Save karte hi naya offer sab ko dobara dikhta hai. "Preview popup" button se pehle khud dekho.
* **Google & SEO** - Search Console, sitemap, SEO title/description, share picture, Google sign-in, Analytics.
* **Data Safety** - database status, pura backup (.json) download, aur settings ka **undo history** (last 30 changes, ek click me restore).
* **Payments / QR**, **Coupons**, **Products**, **Orders**, **Customers**, **Account** (admin password change) - pehle jaise.

## Google ke saath kaise chalayein
1. **Search Console:** https://search.google.com/search-console -> Add property -> *URL prefix* -> apni site ka address.
   Verification file project me already hai: `https://aapka-site.vercel.app/google0968e13447db56e9.html` browser me khulni chahiye -> **Verify** dabao.
2. Search Console -> **Sitemaps** -> `sitemap.xml` add karo (har product automatically aata hai). `robots.txt` bhi ready hai.
3. **Sign in with Google (customers ke liye):** Admin -> Google & SEO me steps likhe hain. Short me: Google Cloud Console -> Credentials ->
   OAuth client ID (Web application) -> *Authorized JavaScript origins* me apni site ka address -> Client ID admin me paste karo.
   Secret key nahi chahiye. Login/Register page par "Continue with Google" button aa jayega.
4. Har page par title/description/share-preview/product schema server se inject hota hai, isliye Google ko sab saaf padhne ko milta hai.

## Purana data lana (optional, ek baar)
```bash
pip install -r requirements.txt
export DATABASE_URL="postgresql://..."      # Windows: set DATABASE_URL=...
python migrate_old_data.py purana/store.db purana_folder_jisme_product_images_hain
```

## Admin password set / reset
* Admin -> **Account**: username/password badlo.
* Admin -> **Customers**: kisi customer ka password reset.
* Password bhool gaye: admin login par **Forgot password?** -> `ADMIN_RECOVERY_KEY` + naya password.

## Online payment (UPI QR)
Admin -> **Payments / QR**: UPI ID ya apni QR image daalo; COD aur UPI dono on/off. Customer UTR bhejta hai, admin Orders me *Mark as paid / Reject* karta hai.

## Local chalana
```bash
pip install -r requirements.txt
python app.py        # DATABASE_URL na ho to local store.db (SQLite) use hota hai
```
Limits (free): Vercel request 4.5 MB (pictures 4 MB se chhoti; badi pictures admin me apne aap chhoti ho jaati hain), Neon 0.5 GB storage.
