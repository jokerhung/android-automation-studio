# Plan: tính năng Test Plan — quản lý và chạy test case trên điện thoại

**Trạng thái:** đã triển khai P0–P5 ngày 27/11/2026, **chưa commit**. Đã kiểm tra thật trên giả lập và một điện thoại thật. Người dùng chọn không thử rút cáp và tự mở file xuất bằng Microsoft Excel (cuối P5).
**Cơ sở:** viết ngày 27/11/2026 trên nhánh `feat/expo-device-hub-live-view` (commit `5213c1e`, cộng các thay đổi Phone Farm chưa commit).

## 1. Mục tiêu và phạm vi

Thêm tab **Test Plan**:

- Quản lý **project** (thêm, xoá), hiển thị dạng **card**.
- Mỗi project có nhiều **test suite** (thêm, xoá), hiển thị dạng **bảng**.
- Mỗi test suite có nhiều **test case** (thêm, sửa, xoá), hiển thị dạng **bảng**.
- Test case gồm: **ID, Step, Expected, Result, Reason**. Result là **OK**, **NG**, **Chưa xác định** hoặc **Lỗi**.
- Chọn **một test suite**, **một điện thoại**, **mode (Flash/Pro)**, bấm **RUN**. Các test case chạy **lần lượt**: case trước kết thúc và có kết quả thì case sau mới bắt đầu.
- Khi chạy, chỉ định ứng dụng được kiểm thử bằng cách **nhập tên package** hoặc **chọn file APK để cài đặt**.
- Giữa các case, chọn **để nguyên** ứng dụng hoặc **tắt hẳn tiến trình ứng dụng** được kiểm thử.
- **Nhiều suite chạy song song** được nếu mỗi suite dùng một điện thoại khác nhau.
- **Nhập và xuất Excel** cho từng suite, theo mẫu cố định của Test Plan.
- Tiến độ, Result và Reason hiện ngay trên giao diện.

Ngoài phạm vi bản đầu: đổi tên project/suite, nhập CSV hoặc `.xls`, tự đặt cột cho mẫu Excel, kéo thả đổi thứ tự, chỉ chạy các case được chọn, chạy lại riêng case NG, chạy **cùng một suite** trên nhiều máy một lúc, xoá dữ liệu ứng dụng, cài `.aab`/`.apks`/`.xapk` hoặc bộ split APK, tự gỡ ứng dụng cũ, sửa tay Result, đặt lịch chạy suite, nhân bản suite.

## 2. Những gì dùng lại được

| Thành phần | Cách dùng |
|---|---|
| `admit_tasks` (`task_admission_service.py`) | Gửi từng test case thành một tác vụ, `require_explicit_device=True`, `ingress="test_plan"` |
| `farm_batch_service.py` | Mẫu cho vòng lặp nền: ghi `session_id` trước khi gửi, đối chiếu phiên bị mất, giãn cách lần khởi chạy, xử lý khi tắt server |
| `_persist_terminal_session_status` (`task_queue_service.py`) | Thêm móc báo phiên kết thúc và móc "Stop all", cạnh móc của Phone Farm |
| `data_engine/storage.py` | Thêm bảng SQLite |
| `farm_verdict.py` | Dùng lại `load_outcome` và `failure_reason`. Quy tắc chấm viết riêng (mục 5) |
| `record_video` trong hàng đợi | Mặc định không lưu video, có ô **Lưu video** như Phone Farm |
| `DeviceLiveView viewOnly` | Xem màn hình máy đang chạy |
| `GET /api/devices` | Danh sách điện thoại |
| `SameOriginBoundaryMiddleware` | Áp cho cả yêu cầu tải file lên |

Mỗi test case là **một tác vụ và một phiên riêng**. Nhờ vậy mỗi case có log, bước chạy và liên kết sang Workspace riêng, một case lỗi không làm hỏng các case sau, và không phải sửa lõi tác nhân. Đổi lại, mỗi case tốn thời gian khởi động tiến trình (đo ở P0).

**Thư viện mới:** `openpyxl` để đọc ghi `.xlsx` (MIT). Không cần `python-multipart`: file được gửi nguyên làm thân yêu cầu (`application/octet-stream`), nhờ vậy giới hạn dung lượng áp được ngay trong lúc nhận, và yêu cầu không thuộc loại cross-origin "đơn giản". Đọc tên package và phiên bản từ APK bằng `pyaxmlparser` (không cần Android SDK). Đã kiểm tra: giấy phép Apache-2.0; bản mới nhất 0.3.31 phát hành tháng 3/2024, ít được cập nhật; đọc đúng như `aapt` trên APK Cài đặt (74 MB, 6,6 giây) và APK helper của ARTEMIS. Cập nhật cả `uv.lock`, rồi kiểm tra `install.ps1`, `install.sh` theo `AGENTS.md`.

**Cài APK:** không truyền `app_path` vào `admit_tasks`, vì tác nhân sẽ cài lại ở **mỗi** tác vụ. Bộ chạy suite tự cài một lần (mục 6.3).

## 3. Giao diện

Bản thiết kế bấm thử được: [test-plan-ui-mockup.html](test-plan-ui-mockup.html) (mở bằng trình duyệt, dữ liệu mẫu). Khi bảng hẹp hơn 900 px, cột **Trạng thái** gộp vào cột **Result** để cột **Reason** không bị khuất.

Route `/test-plan/`, thêm vào thanh điều hướng sau **Phone Farm**. Vì giao diện là static export, màn hình bên trong dùng query: `/test-plan/?project=<id>&suite=<id>`. Tải lại trang và nút Back vẫn đúng. ID không tồn tại thì báo và quay về danh sách.

Chữ trên giao diện có tiếng Anh và tiếng Việt (`catalogs.ts`).

### 3.1 Danh sách project (card)

```
Test Plan                                            [+ Thêm project]
Đang chạy: Đăng nhập · Sony A204SO 3/6 [Mở] [Dừng]  |  Giỏ hàng · :5555 1/9 [Mở] [Dừng]
┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐
│ App Bán hàng  🗑 │ │ App Giao hàng 🗑 │ │ App Quản lý   🗑 │
│ mô tả ngắn       │ │ …                │ │ …                │
│ 3 suite · 24 case│ │ 1 suite · 8 case │ │ 0 suite          │
│ ● 2 suite đang chạy│ │                │ │                  │
└──────────────────┘ └──────────────────┘ └──────────────────┘
```

- Thêm: tên (bắt buộc, không trùng), mô tả (tuỳ chọn).
- Bấm card để mở project.
- Lưới tự co: màn hình hẹp còn một cột.
- Dải **Đang chạy** liệt kê mọi lượt đang chạy trên toàn server, kèm tiến độ.

### 3.2 Trong project: bảng test suite

| Tên suite | Số case | Đang chạy | Lần chạy gần nhất | Kết quả | |
|---|---|---|---|---|---|
| Đăng nhập | 6 | Sony A204SO · 3/6 | 27/11 14:02 · Flash | 5 OK · 1 NG | Mở · Xoá |

- Thêm suite: tên (bắt buộc, không trùng trong project).
- Cột **Kết quả** có thêm số "Lỗi" và "Chưa xác định" khi khác 0.

### 3.3 Trong suite: bảng test case và phần chạy

```
Điện thoại [Sony A204SO ▾]  Mode [Flash ▾]  ☐ Lưu video
Ứng dụng: ( ) Không chỉ định  (•) Package [com.example.app]  ( ) File APK [Chọn file…]
Giữa các case: (•) Để nguyên  ( ) Tắt hẳn ứng dụng
                                                          [▶ RUN]  [Dừng]
Tiến độ: ███████░░░░░ 3/6   OK 2 · NG 1 · Chưa xác định 0 · Lỗi 0   [Hiện màn hình]
┌───────┬──────────────┬───────────────┬───────────┬───────────────┬─────────────┬─────┐
│ ID    │ Step         │ Expected      │ Trạng thái│ Result        │ Reason      │     │
├───────┼──────────────┼───────────────┼───────────┼───────────────┼─────────────┼─────┤
│ TC-001│ Mở app, …    │ Hiện trang …  │ Xong      │ OK            │ Thấy tiêu đề│ ✎ 🗑│
│ TC-002│ Nhập sai mật…│ Báo lỗi "…"   │ Xong      │ NG            │ Không có báo│ ✎ 🗑│
│ TC-003│ …            │ …             │ Đang chạy │ —             │             │ ✎ 🗑│
│ TC-004│ …            │ …             │ Chờ       │ —             │             │ ✎ 🗑│
└───────┴──────────────┴───────────────┴───────────┴───────────────┴─────────────┴─────┘
[+ Thêm test case] [Nhập Excel] [Xuất Excel] [Tải mẫu]   Lịch sử: [27/11 14:02 · Flash ▾]
```

**Test case**

- Thêm và sửa trong hộp thoại. **Step** và **Expected** là ô nhiều dòng, bắt buộc, tối đa 4.000 ký tự mỗi ô.
- **ID** tự sinh (`TC-001`, `TC-002`…), sửa được, không trùng trong suite (không phân biệt hoa thường), tối đa 40 ký tự. Số tự sinh không dùng lại sau khi xoá.
- Thứ tự chạy là thứ tự trong bảng.
- **Result** và **Reason** chỉ đọc, do lần chạy tạo ra.
- Chữ dài được rút gọn trong ô; bấm vào dòng để xem đầy đủ, cùng liên kết **Chi tiết** sang Workspace.

**Ứng dụng được kiểm thử** (chọn một):

| Lựa chọn | Người dùng làm | Khi chạy |
|---|---|---|
| **Không chỉ định** | Không nhập gì | Tác nhân tự tìm ứng dụng theo Step. Không chọn được **Tắt hẳn ứng dụng** |
| **Package** | Nhập tên package; điền sẵn giá trị lần trước của suite | Kiểm tra ứng dụng đã cài trên máy; không cài gì |
| **File APK** | Chọn hoặc kéo thả một file `.apk` | Cài lên máy một lần trước case đầu; package đọc từ file |

- Chọn file thì tải lên ngay, có thanh tiến độ. Tải xong hiện tên ứng dụng, package, phiên bản và dung lượng; người dùng không phải gõ package.
- Ô **Cấp sẵn quyền khi cài** mặc định bỏ tick, vì hộp thoại xin quyền có thể chính là thứ cần kiểm thử.
- Lúc đang cài, thanh tiến độ ghi **Đang cài đặt**. Cài lỗi thì hiện lý do ngay trên giao diện.

**Chạy**

- RUN bị khoá khi suite trống, chưa chọn máy, máy `offline`/`unauthorized`, máy đã có lượt Test Plan khác, suite đang chạy, chọn **Package** mà chưa nhập, chọn **File APK** mà file chưa tải xong hoặc không đọc được, hoặc chọn tắt ứng dụng khi **Không chỉ định** ứng dụng. Giao diện ghi rõ lý do.
- Hộp xác nhận ghi: số case, điện thoại, mode, cách xử lý giữa các case, package, tên file APK và phiên bản sẽ được cài (nếu có), có lưu video hay không, và nhắc về chi phí gọi mô hình.
- Máy đang bận việc ngoài Test Plan thì lượt chạy **chờ**, và giao diện ghi rõ lý do.
- Tiến độ = số case đã kết thúc trên tổng số case. Case đang chạy có dòng nổi bật, thời gian đã chạy và bước mới nhất của tác nhân.
- Giao diện hỏi server mỗi 2 giây, như Phone Farm. Đóng hoặc tải lại trang không làm dừng lượt chạy.
- Bảng hiện lượt đang chạy hoặc lượt mới nhất. Ô **Lịch sử** mở lại lượt cũ, hiển thị đúng nội dung case tại thời điểm chạy.
- Case bị sửa sau lượt mới nhất được ghi "Đã sửa, chưa chạy lại" và không hiện Result cũ ở bảng hiện tại. Case mới thêm hiện "Chưa chạy".
- Khi suite đang chạy vẫn sửa được test case; thay đổi chỉ áp dụng cho lượt sau.

**Xoá:** luôn có hộp xác nhận, ghi rõ số suite và case sẽ mất. Không xoá được project hoặc suite đang chạy.

## 4. Dữ liệu

Thêm vào `artemis/data_engine/storage.py`:

```
tp_projects    id, name (duy nhất), description, created_at
tp_suites      id, project_id, name (duy nhất trong project), app_package,
               next_case_number, revision, created_at
tp_cases       id, suite_id, code (duy nhất trong suite), step, expected,
               position, created_at, updated_at
tp_runs        id, suite_id, device_serial, profile, record_video,
               between_cases ('keep' | 'kill'),
               app_source ('none' | 'package' | 'apk'), app_package,
               apk_id, apk_filename, apk_sha256, grant_permissions,
               app_version_name, app_version_code,
               case_timeout_seconds, status, error, created_at, finished_at
tp_apks        id, filename, size, sha256, package, label,
               version_name, version_code, uploaded_at, last_used_at
tp_run_items   id, run_id, case_id, position,
               code, step, expected,          -- bản chụp lúc bấm RUN
               status, result, reason, verdict_source,
               session_id, started_at, finished_at
```

- `id` là UUID; `code` là ID người dùng nhìn thấy.
- Result và Reason lưu ở **lượt chạy**, không lưu trên test case. Nhờ vậy giữ được lịch sử và sửa case không làm sai kết quả cũ.
- `revision` tăng mỗi khi test case của suite thay đổi; dùng để chặn ghi đè khi nhập Excel.
- `tp_suites.app_package` ghi nhớ package dùng lần trước để điền sẵn.
- Repo hiện không bật khoá ngoại để xoá dây chuyền, nên xoá project/suite phải **xoá tường minh** các bảng con trong một giao dịch. Xoá case giữ nguyên lịch sử vì `tp_run_items` có bản chụp.
- Xoá project/suite không xoá phiên trong History.
- Tính năng dọn history có thể xoá phiên cũ. Result và Reason vẫn còn; liên kết **Chi tiết** phải báo "phiên đã bị xoá".
- Hai unique index trên các lượt đang hoạt động (`preparing`, `running`, `stopping`): mỗi **điện thoại** tối đa một lượt, và mỗi **suite** tối đa một lượt.

| `tp_run_items.status` | Nghĩa |
|---|---|
| `waiting` | Chờ tới lượt hoặc chờ máy rảnh |
| `dispatched` | Đang chạy |
| `done` | Đã kết thúc và có Result |
| `cancelled` | Không chạy tiếp vì lượt bị dừng |
| `interrupted` | Server dừng giữa chừng |

| `tp_run_items.result` | Hiển thị | Excel | Nghĩa |
|---|---|---|---|
| `ok` | OK | `OK` | Đạt Expected |
| `ng` | NG | `NG` | Phần mềm không đạt Expected hoặc không làm được bước yêu cầu |
| `unknown` | Chưa xác định | `UNKNOWN` | Case chạy xong nhưng không đủ căn cứ để kết luận |
| `error` | Lỗi | `ERROR` | Không chạy được hoặc chạy dở: mất kết nối, máy bị khoá, lỗi mô hình, quá thời gian, không tắt được ứng dụng |
| trống | — | để trống | Chưa chạy, đang chạy, bị huỷ hoặc bị gián đoạn |

Trạng thái lượt chạy: `preparing` (chờ máy và cài APK), `running`, `stopping`, `finished`, `failed` (không chuẩn bị được ứng dụng, hoặc không dùng tiếp được điện thoại), `cancelled`, `interrupted`.

## 5. Chấm Result và Reason

Đây là phần rủi ro nhất. Theo kết quả P0 của Phone Farm, phiên `completed` **chưa chắc là đạt**.

Nguyên tắc:

- **Thiếu dữ liệu thì không bao giờ là OK.**
- Lỗi hạ tầng là **Lỗi**, không phải NG. Reason ghi nguyên nhân.
- Result khác OK luôn phải có Reason.

### 5.1 Prompt gửi cho tác nhân

Server ghép Step và Expected theo một mẫu cố định trong `testplan_verdict.py` (mẫu thật viết bằng tiếng Anh; ý chính như sau):

```
Bạn đang chạy một test case.
APP: <package; bỏ dòng này nếu không chỉ định>
STEP: <step>
EXPECTED: <expected>
Thực hiện đúng các bước, sau đó đối chiếu màn hình thực tế với EXPECTED.
Không tự làm thêm bước để ép kết quả đạt. Chỉ kết luận OK khi đã quan sát
được bằng chứng.
```

Bản Flash và Pro thêm phần riêng bên dưới.

### 5.2 Flash — mô hình tự đánh giá

- Yêu cầu `explanation` của `report_task_status` bắt đầu bằng đúng một dòng `TESTCASE_RESULT: OK` hoặc `TESTCASE_RESULT: NG`, sau đó là lý do ngắn nêu điều đã quan sát, viết cùng ngôn ngữ với Expected.
- Server đọc báo cáo từ bước cuối trong bảng `steps` (`action_taken.action = "report_task_status"`), **không đọc từ log**.
- Có dòng kết quả hợp lệ: Result theo dòng đó, phần còn lại là Reason.
- Có báo cáo nhưng thiếu hoặc sai dòng kết quả: **Chưa xác định**, Reason là nguyên văn báo cáo.
- Dòng ghi OK nhưng `status` là `failed`: mâu thuẫn, **Chưa xác định**.
- Không có báo cáo: **Lỗi**, Reason lấy từ `failure_reason`.
- `verdict_source = "agent"`. Giao diện và file Excel ghi **"Tác nhân tự đánh giá"**.

### 5.3 Pro

- Prompt yêu cầu plan khai báo **đúng một** mục kiểm tra loại assert, chép nguyên văn Expected, không thêm mục verify. Prompt **không viết sẵn cú pháp** `assert:`, vì Planner tự thêm cú pháp đó và khai trùng hai mục (đo ở P0). Prompt cũng yêu cầu dừng ngay khi phần tử mà bước cần không tồn tại. Mức kiểm tra là `checkpoints`.
- Chấm từ `run_outcome.json`:
  - `tests.failed > 0` → **NG**; Reason lấy từ `failed_items[].evidence`.
  - `task_status = completed`, `passed > 0`, và `failed = inconclusive = unchecked = 0` → **OK**; Reason lấy từ bằng chứng trong `check_ledger.jsonl`.
  - Phiên kết thúc nhưng không đủ hai điều kiện trên → **Chưa xác định**, Reason nêu phần chưa kiểm được.
  - Tiến trình bị lỗi hoặc không chạy được → **Lỗi**.
- `verdict_source = "checker"`.
- Planner tự viết các mục kiểm tra, nên chưa chắc giữ đúng Expected, cũng có thể thêm mục khác. P0 phải kiểm chứng điều này trước.

## 6. Backend

File mới trong `apps/admin_console`: `routers/testplan.py`, `schemas/testplan_schema.py`, `database/repositories/testplan_repository.py`, `services/testplan_run_service.py`, `services/testplan_verdict.py`, `services/testplan_excel.py`, `services/testplan_app.py` (tải lên, đọc, cài và tắt ứng dụng). Tiền tố `testplan_` thay cho `test_` để pytest không coi mã nguồn là file test.

### 6.1 API

| Method và path | Việc |
|---|---|
| `GET /api/test-plan/projects` | Danh sách project kèm số suite, số case, số lượt đang chạy |
| `POST /api/test-plan/projects` | Thêm project |
| `DELETE /api/test-plan/projects/{id}` | Xoá project |
| `GET /api/test-plan/projects/{id}/suites` | Danh sách suite kèm tóm tắt lượt gần nhất và lượt đang chạy |
| `POST /api/test-plan/projects/{id}/suites` | Thêm suite |
| `DELETE /api/test-plan/suites/{id}` | Xoá suite |
| `GET /api/test-plan/suites/{id}` | Suite, danh sách case, lượt mới nhất, danh sách lượt cũ |
| `POST /api/test-plan/suites/{id}/cases` | Thêm case |
| `PUT /api/test-plan/cases/{id}` | Sửa case |
| `DELETE /api/test-plan/cases/{id}` | Xoá case |
| `POST /api/test-plan/suites/{id}/runs` | Chạy: `device_serial`, `profile`, `record_video`, `between_cases`, `app_source`, `app_package` hoặc `apk_id`, `grant_permissions` |
| `POST /api/test-plan/apks?filename=` | Tải APK lên; trả `apk_id`, package, tên, phiên bản, dung lượng |
| `GET /api/test-plan/apks/{id}`, `GET /api/test-plan/apks/config` | Thông tin một APK; có cho tải lên không và giới hạn dung lượng |
| `GET /api/test-plan/runs/active` | Mọi lượt đang chạy, kèm tiến độ |
| `GET /api/test-plan/runs/{id}` | Tiến độ và kết quả từng case |
| `POST /api/test-plan/runs/{id}/stop` | Dừng lượt chạy |
| `GET /api/test-plan/excel-template` | Tải file mẫu |
| `POST /api/test-plan/suites/{id}/import` | Nhập Excel: `mode` (`merge`, `replace`), `dry_run`, `revision` |
| `GET /api/test-plan/suites/{id}/export?run_id=` | Xuất Excel; không có `run_id` thì xuất bảng hiện tại |

Mã lỗi: 404 không tồn tại; 409 trùng tên hoặc ID, máy hoặc suite đã có lượt chạy, xoá thứ đang chạy, suite đã đổi sau khi xem trước file nhập; 413 file quá lớn; 422 dữ liệu hoặc file sai, suite trống, máy chưa sẵn sàng, package sai hoặc chưa cài, APK hỏng hoặc đã hết hạn. Quyền truy cập giống `/api/run`.

### 6.2 Bộ chạy suite (`testplan_run_service.py`)

Vòng lặp nền trong lifespan, đánh thức khi có sự kiện và tối đa mỗi 1 giây. Mỗi lượt đang chạy được xử lý **độc lập**. Lượt mới ở `preparing`; khi máy rảnh thì chuẩn bị ứng dụng (mục 6.3), xong mới sang `running`. Việc cài chạy nền, không chặn vòng lặp của các lượt khác.

1. Còn case `dispatched` thì chờ. **Không bao giờ có hai case của cùng một lượt chạy cùng lúc.**
2. Lấy case `waiting` tiếp theo. Máy bận thì chờ.
3. Nếu lượt chọn tắt ứng dụng thì thực hiện mục 6.4.
4. Ghi `session_id` rồi gọi `admit_tasks`.
5. Phiên kết thúc (qua móc, hoặc qua bước đối chiếu như Phone Farm) thì chấm theo mục 5 và **ghi Result xong** mới sang case sau.
6. **Giới hạn thời gian mỗi case:** mặc định 10 phút. Flash mặc định không giới hạn số bước, nên thiếu mốc này thì một case kẹt sẽ chặn cả suite. Quá hạn thì `stop_tasks(session_id=…)`, **chờ phiên dừng hẳn**, rồi ghi case là Lỗi.
7. Một case NG, Chưa xác định hoặc Lỗi **không dừng suite**. Riêng khi máy mất kết nối, bị khoá hoặc không nhận được tác vụ, case đó là Lỗi, các case còn lại của lượt thành `cancelled` kèm lý do, để tránh một dãy lỗi giống nhau.
8. Hết `waiting` và `dispatched` thì đóng lượt.
9. **Mất điện thoại giữa chừng:** cứ 5 giây kiểm tra một lần; máy vắng mặt hoặc không ở trạng thái `device` liên tục 30 giây thì dừng tác vụ, case là **Lỗi** (kể cả khi tác nhân đã kịp kết luận), các case còn lại bị huỷ. ADB trả danh sách rỗng không tính là mất máy. Thiếu bước này, tác nhân tiếp tục chạy mù đến hết giới hạn 10 phút (đã gặp khi thử thật).

**Dừng:** chuyển lượt sang `stopping`, huỷ các case đang chờ, chỉ dừng phiên của lượt này; lượt khác không bị ảnh hưởng. "Stop all" trong Workspace dừng mọi lượt. Dừng riêng phiên đang chạy từ Workspace thì case đó `cancelled`, suite chạy tiếp.

**Khởi động lại server:** mọi lượt còn dở thành `interrupted`, không tự chạy lại.

### 6.3 Chuẩn bị ứng dụng: package hoặc file APK

**Nhập package:** kiểm tra đúng định dạng tên package (vì giá trị đi vào lệnh `adb shell`), rồi dùng `pm path` để chắc ứng dụng **đã cài** trên máy được chọn. Chưa cài thì không tạo lượt chạy (422). Package được ghi vào prompt của mọi case. Bản đầu không bật `locked_app_package`, vì test case có thể cần mở ứng dụng khác.

**Tải APK lên:**

- Chỉ nhận `.apk`, tối đa 500 MB. Ghi thẳng xuống đĩa theo từng khối, không đọc cả file vào bộ nhớ; kiểm tra giới hạn ngay trong lúc nhận. Giao diện dùng thời gian chờ riêng cho tải lên, không dùng mốc 60 giây của API thường.
- Lưu trong thư mục dữ liệu của ARTEMIS với tên là `apk_id`. Tên file gốc chỉ để hiển thị, không dùng làm đường dẫn.
- Đọc package, tên ứng dụng và phiên bản ngay khi tải xong. Không đọc được thì từ chối và xoá file.
- Giữ file 24 giờ kể từ lần dùng cuối để chạy lại không phải tải lại, sau đó tự xoá. Không xoá file mà lượt đang hoạt động còn dùng. File đã xoá thì giao diện yêu cầu tải lại. Thông tin phiên bản vẫn còn trong lịch sử lượt chạy.

**Cài đặt:**

- Chạy khi máy rảnh: `adb -s <serial> install -r <file>`, thêm `-g` nếu tick **Cấp sẵn quyền**. Gọi bằng danh sách tham số, không ghép chuỗi lệnh. Giữ máy cho lượt này trong lúc cài, để Phone Farm, lịch hoặc tác vụ khác không chen vào; server giữ khoá `DeviceExecutionLock` của máy. Vì khoá này mang PID của server, đường dừng tác vụ và `/api/status` **bỏ qua khoá của chính server**; nếu không, "Stop all" sẽ tắt luôn server.
- Chỉ coi là thành công khi `adb` báo `Success`, sau đó `pm path` thấy package. Quá 5 phút là lỗi.
- **Không tự gỡ ứng dụng và không tự cho phép hạ phiên bản.** Khác chữ ký hoặc phiên bản thấp hơn thì báo nguyên mã lỗi của Android kèm giải thích; người dùng tự quyết định gỡ, vì gỡ sẽ mất dữ liệu.
- Một số điện thoại hiện hộp thoại xác nhận khi cài qua USB. Giao diện nhắc nhìn màn hình điện thoại khi bước cài lâu hơn bình thường.
- Cài lỗi: lượt thành `failed`, mọi case là **Lỗi** với cùng lý do, không chạy case nào.
- Bấm **Dừng** khi đang cài: huỷ lượt và không chạy case. Android có thể vẫn cài xong, nên giao diện không khẳng định là đã huỷ cài.
- Chỉ cài **một lần mỗi lượt**. Cài xong không tự mở ứng dụng; Step cần ghi "Mở app".

### 6.4 Giữa các case: để nguyên hoặc tắt hẳn ứng dụng

"Tắt hẳn tiến trình" là tắt **ứng dụng được kiểm thử trên điện thoại**, không phải tiến trình ARTEMIS trên máy chủ (mỗi case vốn đã dùng một tiến trình ARTEMIS riêng).

| Lựa chọn | Hành vi |
|---|---|
| **Để nguyên** (mặc định) | Server không làm gì. Case sau bắt đầu từ màn hình case trước để lại, nên dùng được cho chuỗi case nối tiếp nhau |
| **Tắt hẳn ứng dụng** | Server chạy `adb -s <serial> shell am force-stop <package>`. Case sau mở ứng dụng từ đầu |

Quy tắc cho **Tắt hẳn ứng dụng**:

- Áp dụng **trước mọi case, kể cả case đầu**, để case nào cũng có điểm bắt đầu như nhau.
- Chỉ chạy lệnh sau khi case trước đã ghi Result, và máy không bận tác vụ khác. Kiểm tra máy rảnh, tắt ứng dụng và gửi case nên làm liền nhau; một tiến trình ngoài server (CLI, MCP) vẫn có thể chen vào khoảng rất ngắn này.
- Bắt buộc đã chỉ định ứng dụng bằng **Package** hoặc **File APK** (mục 6.3). Việc kiểm tra bằng `pm path` là cần thiết vì `force-stop` với package sai không báo lỗi.
- Lệnh thất bại thì **không chạy case** trên trạng thái bẩn; xử lý như lỗi ở bước 7 mục 6.2.
- Chỉ tắt tiến trình. **Không xoá dữ liệu**, nên đăng nhập và dữ liệu đã lưu vẫn còn.

Ở cả hai lựa chọn, Step nên ghi rõ điểm bắt đầu khi cần, ví dụ "Mở app X". Hộp thoại thêm case hiện gợi ý này.

### 6.5 Chạy song song nhiều suite

- Nhiều lượt chạy cùng lúc được khi **khác suite và khác điện thoại**.
- Chọn máy đã có lượt Test Plan thì bị từ chối (409), không xếp hàng ngầm. Giao diện hiện máy đó đang chạy suite nào.
- Các lượt dùng chung nhịp giãn cách 3 giây giữa hai lần khởi chạy, để tránh dồn yêu cầu vào API mô hình.
- Giới hạn toàn server (`ARTEMIS_CONCURRENCY_MODE`, `ARTEMIS_MAX_CONCURRENT_TASKS`) vẫn áp dụng; nếu đang đặt thì hiển thị cảnh báo như Phone Farm.
- Tải tăng theo số máy. Kết quả đo của Phone Farm chỉ đến 5 thiết bị, chưa đo riêng cho Test Plan.

## 7. Nhập và xuất Excel

### 7.1 Mẫu file (`.xlsx`)

Nhập và xuất dùng **chung một mẫu**, nên file xuất ra sửa xong nhập lại được.

**Sheet `TestCases`** — dòng 1 là tiêu đề, mỗi case một dòng:

| Cột | Tiêu đề | Khi nhập | Khi xuất |
|---|---|---|---|
| A | `ID` | Tuỳ chọn; trống thì tự sinh | ID của case |
| B | `Step` | Bắt buộc | Nội dung bước |
| C | `Expected` | Bắt buộc | Kết quả mong đợi |
| D | `Result` | Bỏ qua | `OK`, `NG`, `UNKNOWN`, `ERROR` hoặc trống |
| E | `Reason` | Bỏ qua | Lý do |
| F | `Status` | Bỏ qua | Chưa chạy, Chờ, Đang chạy, Xong, Đã huỷ, Gián đoạn, Đã sửa |

- Tiêu đề **cố định bằng tiếng Anh** ở cả hai ngôn ngữ giao diện, không phân biệt hoa thường, nhận theo tên chứ không theo vị trí cột. Cột lạ bị bỏ qua. Thiếu `Step` hoặc `Expected` thì từ chối file.
- Một ô có nhiều dòng (Alt+Enter) được giữ nguyên, ví dụ mỗi bước một dòng trong `Step`.
- Dòng trống hoàn toàn bị bỏ qua.

**Sheet `Info`** (chỉ để đọc, bỏ qua khi nhập): project, suite, thời điểm xuất; nếu kèm lượt chạy thì thêm điện thoại, mode, nguồn chấm, cách xử lý giữa các case, package, tên file APK, phiên bản đã cài, thời gian chạy và tổng số OK/NG/UNKNOWN/ERROR.

**Sheet `Guide`** (chỉ có trong file mẫu tải về): giải thích từng cột bằng tiếng Anh và tiếng Việt, kèm 2 case ví dụ. Sheet `TestCases` của file mẫu chỉ có dòng tiêu đề, để không nhập nhầm dữ liệu ví dụ.

### 7.2 Nhập vào suite

Hai chế độ:

- **Gộp** (mặc định): ID trùng thì cập nhật Step và Expected; ID mới hoặc trống thì thêm vào cuối theo thứ tự trong file; case không có trong file được giữ nguyên.
- **Thay toàn bộ:** suite sau khi nhập đúng bằng file, theo thứ tự trong file. Case không có trong file bị xoá. Lịch sử chạy vẫn còn. Case trùng ID giữ nguyên định danh nội bộ.

Hai bước:

1. **Xem trước** (`dry_run`): hiện số case sẽ thêm, cập nhật, không đổi, bị xoá, cùng danh sách lỗi theo **số dòng Excel**.
2. **Xác nhận:** ghi trong một giao dịch. **Có một dòng lỗi thì không nhập gì.** Suite đã thay đổi sau khi xem trước thì trả 409 và yêu cầu xem lại.

Lỗi dòng: thiếu Step hoặc Expected, quá độ dài, ID trùng nhau trong file. Case có nội dung không đổi thì không cập nhật `updated_at`, nên Result gần nhất vẫn còn hiệu lực. Sau khi nhập, bộ đếm ID tự sinh phải vượt qua số `TC-nnn` lớn nhất trong file.

Giới hạn: chỉ `.xlsx`, tối đa 5 MB và 500 case mỗi suite. Đọc ở chế độ chỉ đọc, lấy giá trị đã tính của công thức (`data_only`), giới hạn số dòng và cột được đọc. Ô số hoặc ngày được đổi thành chữ.

### 7.3 Xuất từ suite

- Mặc định xuất **bảng đang xem**: lượt đang chọn trong **Lịch sử** (đúng bản chụp lúc chạy), hoặc bảng hiện tại.
- Chưa chạy lần nào vẫn xuất được, các cột kết quả để trống.
- Đang chạy vẫn xuất được; file phản ánh trạng thái tại thời điểm xuất.
- Tên file: `<project>_<suite>_<yyyymmdd-hhmm>.xlsx`, bỏ ký tự không hợp lệ, giữ được tiếng Việt.
- Định dạng: tiêu đề cố định khi cuộn, tự xuống dòng, độ rộng cột đặt sẵn, tô màu Result (vẫn có chữ).
- **An toàn:** mọi ô ghi dưới dạng **chữ**, kể cả khi bắt đầu bằng `=`, `+`, `-`, `@`, để nội dung từ mô hình hoặc từ màn hình ứng dụng không chạy thành công thức. Loại ký tự điều khiển mà Excel không chấp nhận. Reason dài hơn giới hạn một ô (32.767 ký tự) được cắt và ghi chú.

## 8. Frontend

- `src/app/test-plan/page.tsx`
- `src/features/test-plan/`: `api.ts`, `types.ts`, `logic.ts`, `shared.tsx`, `project-views.tsx`, `suite-view.tsx`, `run-panel.tsx`, `case-dialogs.tsx`, `test-plan-page.tsx`, `test-plan.css`
- Thêm route vào `navigation.tsx`, `_NEXT_ROUTES` trong `server.py` và `scripts/serve-acceptance.py`.
- `lib/api/client.ts` thêm tuỳ chọn gửi file làm thân yêu cầu. Tải APK dùng `XMLHttpRequest` để có tiến độ; xuất Excel và tải file mẫu là liên kết tải xuống thông thường.
- Dùng lại các thành phần trong `components/ui`. Màn hình hẹp: bảng cuộn ngang trong khung riêng, trang không cuộn ngang.
- Result không phân biệt chỉ bằng màu: luôn có chữ.

## 9. Kiểm thử

- **Python — dữ liệu:** CRUD và ràng buộc trùng; xoá dây chuyền; bản chụp không đổi khi sửa case.
- **Python — chấm:** toàn bộ mục 5, gồm dữ liệu thiếu, hỏng, mâu thuẫn.
- **Python — chạy:** tuần tự; hai suite trên hai máy chạy song song; chặn hai lượt trên cùng máy hoặc cùng suite; để nguyên không gọi lệnh ADB; tắt ứng dụng gọi đúng lệnh trước mỗi case; package sai, chưa cài, lệnh lỗi; quá thời gian; dừng một lượt không ảnh hưởng lượt khác; mất máy; khởi động lại.
- **Python — ứng dụng:** ba lựa chọn; package sai định dạng hoặc chưa cài; file sai đuôi, hỏng, quá lớn; tên file chứa đường dẫn; cài đúng một lần mỗi lượt; cài lỗi, quá thời gian, dừng khi đang cài; không có lệnh gỡ nào được gọi; file hết hạn được xoá, file đang dùng được giữ.
- **Python — Excel:** xuất rồi nhập lại không đổi dữ liệu; hai chế độ nhập; xem trước không ghi gì; một dòng lỗi thì không nhập; tiếng Việt và ô nhiều dòng; ô bắt đầu bằng `=`; file hỏng, sai đuôi, quá lớn, quá số dòng; suite đổi sau khi xem trước.
- **Vitest:** card, bảng, hộp thoại, chọn ứng dụng và tải APK, khoá RUN, tiến độ, nhiều lượt đang chạy, hộp thoại nhập, case đã sửa không hiện Result cũ.
- **Playwright:** tạo project → suite → case → nhập Excel → chạy (server giả) → thấy Result và Reason → xuất Excel → tải lại trang → xoá.
- **Máy thật hoặc giả lập:** chạy hai suite song song trên hai máy bằng Flash và Pro, thử cả hai lựa chọn giữa các case, nhập package và cài APK (gồm cài mới, cài đè và khác chữ ký); mở file xuất bằng Excel thật.

Theo `AGENTS.md`, khi triển khai phải cập nhật `README.md` và `README_VI.md` cùng lúc. Kiểm tra giao diện trong bản sao của repo trước, vì `npm run build` thay đổi ngay giao diện server đang chạy ở cổng 8009.

## 10. Các bước triển khai

### P0 — Kiểm chứng cách chấm (chưa làm giao diện)

Viết script gửi test case bằng mẫu prompt ở mục 5 qua `/api/run`, trên ứng dụng Cài đặt. Bộ mẫu ít nhất 10 case: một nửa **đúng ra phải OK**, một nửa **cố ý sai để phải NG** (Expected sai giá trị, nút không tồn tại, thông báo không xuất hiện). Chạy mỗi case 3 lần với Flash và Pro.

| Tiêu chí | Mức đạt |
|---|---|
| Case phải NG bị chấm OK | **0 lần** |
| Có dòng kết quả đúng định dạng | ≥ 95% |
| Result khớp đáp án | ≥ 90% |
| Pro khai báo `assert` đúng với Expected | Kiểm bằng tay toàn bộ lượt chạy |

Đồng thời đo thời gian khởi động và thời gian chạy mỗi case, chi phí token, và thử `force-stop` giữa các case.

**Nếu không đạt:** Flash vẫn giữ cách **mô hình tự đánh giá** như đã chốt. Chỉnh prompt rồi đo lại; nếu vẫn chấm OK sai thì báo số liệu để người dùng quyết định, có thể thêm một bước chấm độc lập (gọi mô hình thêm một lần cho mỗi case). Với Pro, nếu Planner không giữ đúng Expected thì chỉnh cách đưa `assert:` vào prompt. Mẫu số này nhỏ, nên đạt P0 không bảo đảm sẽ không bao giờ chấm sai; vì vậy mỗi kết quả đều giữ liên kết sang phiên để đối chiếu.

#### Kết quả P0 (27/11/2026): **đạt**

Chạy bằng `scripts/testplan_p0.py` qua `/api/run`, trên 4 giả lập Android 14 (tiếng Anh), mô hình đang cấu hình `deepseek-v4.1-flash`. 10 case (5 phải OK, 5 phải NG), mỗi case 3 lần mỗi mode. Ứng dụng Cài đặt được `force-stop` trước mỗi case.

| Tiêu chí | Flash | Pro, prompt đầu | Pro, prompt đã sửa |
|---|---|---|---|
| Case phải NG bị chấm OK | **0** | 0 | **0** |
| Có kết quả OK/NG đúng định dạng | 30/30 (100%) | 23/30 (77%) | 29/30 (97%) |
| Result khớp đáp án | 29/30 (97%) | 23/30 (77%, chưa đạt) | 29/30 (97%) |
| Đúng một `assert`, chép nguyên văn Expected | — | 21/30 | 29/30 |
| Thời gian mỗi case: trung vị (lớn nhất) | 160 s (331 s) | 184 s (604 s) | 161 s (604 s) |
| Token mỗi case, trung vị | khoảng 134 nghìn | khoảng 342 nghìn | khoảng 286 nghìn |

Thời gian khởi động tác vụ (đến lúc có phiên) khoảng 3–6 giây.

- **Flash, lượt lệch duy nhất:** một case phải OK bị chấm **NG**. Tác nhân ngừng cuộn quá sớm và kết luận máy không có mục About, trong khi mục đó có ở cuối danh sách. Nghĩa là Flash vẫn **có thể báo NG sai**; nên mở phiên để kiểm lại case NG.
- **Pro, prompt đầu:** Planner khai thêm hoặc khai trùng mục kiểm tra, checker bỏ sót một mục nên case thành "Chưa xác định" (4 lượt). Một case có nút không tồn tại bị quá 10 phút cả 3 lần.
- **Pro, prompt đã sửa:** lượt lệch còn lại vẫn là case nút không tồn tại, quá 10 phút một lần và được ghi **Lỗi** (không phải NG).
- Không cần bộ chấm độc lập.
- Giới hạn của phép đo: 30 lượt mỗi mode, chỉ trên ứng dụng Cài đặt, một mô hình, trên giả lập. Số liệu không bảo đảm cho ứng dụng và mô hình khác.

### P1 — Dữ liệu và CRUD

Bảng, repository, schema, API quản lý project/suite/case, test Python.

### P2 — Nhập và xuất Excel

`openpyxl`, `test_plan_excel.py`, file mẫu, API nhập/xuất, test Python. Làm trước bộ chạy để có thể nạp sẵn bộ test case thật khi thử.

### P3 — Bộ chạy suite

`test_run_service`, `test_verdict`, tải lên và cài APK, móc trong `task_queue_service`, tắt ứng dụng giữa các case, chạy song song, API chạy và dừng, test Python.

### P4 — Giao diện

Card, bảng, hộp thoại, chọn ứng dụng, bảng điều khiển chạy, danh sách lượt đang chạy, tiến độ, lịch sử, nhập/xuất, hai ngôn ngữ, test Vitest và Playwright.

### P5 — Kiểm tra thật và tài liệu

Chạy hai suite song song trên hai máy, thử rút cáp, dừng giữa chừng, khởi động lại server, mở file xuất bằng Excel. Cập nhật hai README và kiểm tra sáu file theo `AGENTS.md`.

#### Kết quả P1–P5 (27/11/2026)

**Test tự động**

- Python: 103 test của Test Plan đạt. Toàn bộ bộ test trên mã cuối cùng: 2789 đạt; 19 lỗi và 1 `error` (test chập chờn `test_end_to_end_thoughts`), đều có trong danh sách lỗi trước khi làm tính năng này.
- Vitest: 256 test đạt. ESLint sạch. TypeScript còn 6 lỗi cũ. Bản build trong giới hạn dung lượng.
- Playwright: test Test Plan chạy trên **API thật** với SQLite tạm (chỉ giả điện thoại và tác nhân). Cả bộ: 37 đạt, còn 1 lỗi cũ (`workspace-follow`).
- Giao diện được build trong một bản sao ngoài repo, không build đè lên giao diện đang chạy ở cổng 8009.

**Kiểm tra thật trên giả lập** (server thử ở cổng 8011; hàng đợi, tiến trình tác nhân, ADB và mô hình đều thật): 40/40 mục đạt.

- Hai suite chạy song song trên hai giả lập (APK + Flash, package + Pro), cả hai chọn **Tắt hẳn ứng dụng**; case trong mỗi suite chạy lần lượt, mỗi case một phiên.
- Cùng suite trên máy thứ hai bị từ chối.
- Cài APK mới thành công; khác chữ ký và hạ phiên bản thì báo đúng mã lỗi, không chạy case nào, ứng dụng trên máy giữ nguyên; cài đè phiên bản cao hơn (có **Cấp sẵn quyền**) thành công.
- Dừng giữa chừng; package chưa cài bị từ chối.
- File xuất có Result, Reason, phiên bản đã cài, và nhập lại không đổi dữ liệu.
- Tắt ngang server khi đang chạy rồi bật lại: lượt và case thành "gián đoạn", không tự chạy lại, máy rảnh.
- **Mất kết nối giữa chừng:** nối thêm một đường ADB qua mạng tới giả lập rồi `adb disconnect` khi case đang chạy. Lượt kết thúc sau 40 giây: case đang chạy là Lỗi, hai case sau bị huỷ.
- **"Stop all"** với hai lượt đang chạy (gửi khi không có tác vụ nào khác trên máy): cả hai bị huỷ, không case nào chạy thêm, server vẫn sống, không máy nào còn bị giữ.
- **"Stop all" đúng lúc đang cài APK** (server đang giữ khoá máy): lượt bị huỷ, server không bị tắt, máy được trả lại.
- **APK 495 MiB:** tải lên và đọc xong trong 2 giây, bộ nhớ server cao nhất 206 MiB (từ 175 MiB), cài 10 giây trên giả lập; file 520 MiB bị trả 413.
- **Màn hình trực tiếp:** trang suite hiện đúng màn hình giả lập đang chạy, chỉ đi qua đường chỉ xem.

APK dùng để thử là APK không chứa mã, tạo riêng cho phép thử và đã gỡ sau khi xong. Project thử đã xoá; phiên chạy vẫn còn trong History (cả các phiên của P0).

**Điện thoại thật** (Sony A204SO, Android 14, nối USB; người dùng cho phép ngày 27/11/2026): 3/3 mục đạt. APK thử cài xong sau khoảng 2 giây qua giao diện của Test Plan; hai case Flash với **Tắt hẳn ứng dụng** chạy lần lượt, ra đúng một OK và một NG; file xuất có đủ Result, Reason và phiên bản đã cài. Giữa hai case, giao diện có lúc báo "chờ máy" rồi tự chạy tiếp. APK thử đã được gỡ sau khi thử.

**Theo quyết định của người dùng**

- **Rút cáp vật lý: không thử.** Mất kết nối mới được kiểm bằng `adb disconnect` trên giả lập (ở trên).
- **Mở file xuất bằng Microsoft Excel: người dùng tự kiểm** (máy này không cài Excel). File mẫu để mở: `traces/test-plan-excel-check/test-plan-export.xlsx` và `test-plan-template.xlsx`. Về phía mã, file đã được đọc lại bằng `openpyxl`: không có công thức, nhập lại không đổi dữ liệu. **Chưa có kết quả kiểm bằng Excel.**

**Chưa gặp:** hộp thoại xác nhận cài qua USB. Máy Sony cài xong sau khoảng 2 giây mà không chờ thao tác nào được ghi nhận; điện thoại hãng khác có thể hỏi.

**Lỗi tìm được khi triển khai và đã sửa:** **hàng đợi báo sự kiện cho bản sao thứ hai của dịch vụ** trên server thật (gói import được dưới hai tên `admin_console` và `apps.admin_console`; lúc server khởi động tên đầu bị import vòng, sau đó lại dùng được). Vì thế "Stop all" không tới được bộ chạy của Test Plan **và của Phone Farm**, và case quá hạn bị ghi "đã huỷ" thay vì "Lỗi"; nay hàng đợi nạp dịch vụ cùng gói với chính nó, có test khởi động theo đúng thứ tự của server. Tác nhân chạy mù khi mất điện thoại (mục 6.2 bước 9); khoá thiết bị do server giữ lúc cài APK sẽ khiến "Stop all" tắt luôn server; dừng đúng lúc tác vụ cài chưa kịp chạy làm lượt kẹt ở "đang dừng"; ở màn hình 360 px trang bị tràn ngang; hộp thoại dính góc trên trái; cột Result đè lên Reason trên màn hình hẹp.

## 11. Rủi ro

| Rủi ro | Cách xử lý |
|---|---|
| Chấm OK sai (nguy hiểm nhất) | Đo ở P0, thiếu dữ liệu thì không OK, ghi nguồn chấm, giữ liên kết sang phiên |
| Cùng một case, hai lần chạy ra kết quả khác nhau | Giữ lịch sử từng lượt; hướng dẫn viết Step và Expected cụ thể |
| "Để nguyên": một case hỏng làm lệch các case sau | Ghi trong hộp xác nhận; dùng "Tắt hẳn ứng dụng" khi các case độc lập |
| "Tắt hẳn" vẫn còn dữ liệu và đăng nhập của case trước | Ghi rõ trên giao diện; Step tự xử lý trạng thái cần có |
| Nhiều suite song song dùng chung một tài khoản kiểm thử làm kết quả ảnh hưởng nhau | Nhắc dùng tài khoản riêng cho mỗi máy |
| Đụng độ với Phone Farm hoặc lịch chạy trên cùng máy | Hàng đợi theo máy sẵn có; lượt chạy chờ khi máy bận. Giữa hai case, tác vụ khác có thể chen vào và làm đổi trạng thái máy |
| Nhập "Thay toàn bộ" xoá nhầm case | Xem trước số case bị xoá và xác nhận; nên xuất suite ra trước |
| Suite dài tốn thời gian và chi phí | Hộp xác nhận, giới hạn thời gian mỗi case, nút Dừng |
| Tải APK cho phép cài phần mềm lên điện thoại từ trình duyệt; khi server mở ra LAN thì người trong LAN cũng làm được | Cùng quyền truy cập như `/api/run` và chặn yêu cầu khác nguồn; ghi log tên file và SHA-256; biến môi trường `ARTEMIS_TEST_PLAN_APK_UPLOAD=0` để tắt tải lên; chỉ mở LAN trong mạng tin cậy |
| Expected chứa mật khẩu hoặc dữ liệu thật | Nội dung được gửi tới mô hình, lưu trong log và nằm trong file xuất; nhắc dùng tài khoản kiểm thử |

## 12. Quyết định đã chốt

| Điểm | Quyết định |
|---|---|
| Kết quả | OK, NG, **Chưa xác định**, **Lỗi** |
| Flash | Vẫn trả OK/NG do **mô hình tự đánh giá** |
| Ứng dụng được kiểm thử | Khi chạy suite, **nhập tên package** hoặc **chọn file APK để cài** |
| Giữa các case | Người dùng chọn **để nguyên** hoặc **tắt hẳn tiến trình ứng dụng** |
| Thứ tự trong suite | Lần lượt, case trước xong mới chạy case sau |
| Song song | Nhiều suite chạy cùng lúc nếu **khác điện thoại** |
| Excel | **Nhập và xuất** cho từng suite, theo mẫu do Test Plan định nghĩa (mục 7) |
