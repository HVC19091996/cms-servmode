# CMS Service Mode — Server cấp phép ONLINE (GitHub + Render)

Khóa chức năng **SERV MODE** trong CMS Diagnostic. Nút mặc định ẩn; chỉ máy có
**Machine ID** được bạn cấp phép mới thấy. Server chạy online 24/7 trên Render,
danh sách lưu ngay trong GitHub nên không mất khi server ngủ/restart.

- Máy khác **bật CMS + có internet** → tự đẩy Machine ID lên → hiện trong trang admin.
- Bạn **đăng nhập admin** (mật khẩu) → bấm **Cấp quyền / Tắt**.
- "Đã active là dùng mãi": máy được cấp rồi, sau mất mạng vẫn dùng (cache). Thu hồi
  chỉ áp dụng khi máy đó online trở lại.

---

## A. Tạo repo GitHub (1 lần)

1. Đăng nhập https://github.com → **New repository** → tên vd `cms-servmode`
   → để **Public** (hoặc Private đều được) → Create.
2. Tải bộ này lên repo: đẩy 3 file `server.py`, `render.yaml`, `clients.json`.
   (Có thể kéo-thả trên web GitHub: nút **Add file → Upload files**.)

## B. Tạo GitHub Token để server ghi được clients.json (1 lần)

1. https://github.com/settings/tokens → **Fine-grained tokens** → **Generate new token**.
2. Repository access: chọn đúng repo `cms-servmode`.
3. Permissions → **Contents: Read and write**.
4. Generate → **copy token** (dạng `github_pat_...`). Giữ kín.

## C. Deploy lên Render (1 lần)

1. Đăng nhập https://render.com bằng tài khoản GitHub.
2. **New → Web Service** → chọn repo `cms-servmode`.
3. Render tự đọc `render.yaml`. Chọn **Free plan**.
4. Vào **Environment** đặt các biến:
   - `ADMIN_PASSWORD` = mật khẩu admin bạn tự đặt (đổi khác 'admin'!)
   - `GH_TOKEN` = token ở bước B
   - `GH_REPO` = `tên-github/cms-servmode` (vd `hovancuong/cms-servmode`)
   - (`GH_BRANCH`=main, `GH_PATH`=clients.json, `SERVMODE_SECRET` giữ mặc định)
5. Deploy. Xong Render cho bạn link dạng **https://cms-servmode.onrender.com**
   → đây là **link admin** của bạn (mở ra sẽ hỏi mật khẩu).

## D. Trỏ CMS về server online (mỗi máy chạy CMS)

Đặt file **`ServiceMode.cfg`** cạnh `CMSDiagnostic.exe`, nội dung đúng 1 dòng:

```
https://cms-servmode.onrender.com
```

Từ nay máy đó mở CMS + có mạng → tự đẩy ID lên. Bạn mở link admin, bấm **Cấp quyền**.

---

## Dùng hằng ngày
- Mở **https://cms-servmode.onrender.com** → nhập mật khẩu → thấy:
  - **Máy mới check-in**: bấm *Cấp quyền*.
  - **Danh sách đã cấu hình**: bấm *Bật / Tắt* bất cứ lúc nào.
- Không cần bật PC của bạn. Không cần cùng wifi.

## Lưu ý Render Free
- Nếu 15 phút không ai gọi, server "ngủ"; request đầu tiên đánh thức ~30s (hơi chậm
  lần đầu). Máy CMS sẽ tự hiện ở lần mở kế tiếp. Muốn không ngủ: nâng gói, hoặc
  dùng Fly.io.
- Secret `SERVMODE_SECRET` phải khớp `ServiceModeGate.cs` trong CMS. Nếu đổi, phải
  build lại CMS.
