# Plan: tab Phone Farm — chạy một prompt trên nhiều điện thoại

**Trạng thái:** **hoàn thành** theo phạm vi đã chỉnh ngày 27/11/2026. P1–P3 đã làm xong; P4 theo phạm vi người dùng chốt lại (đo đến 5 thiết bị và một bài thử nhanh, mục 6, P4). P5 là phần làm sau, chưa làm.
**Cơ sở:** plan viết trên commit `67fe770`; triển khai trên nhánh `feat/expo-device-hub-live-view` sau commit `d1e50fd`.

## 1. Mục tiêu và phạm vi

Thêm tab **Phone Farm** để kiểm thử một phần mềm trên nhiều điện thoại Android qua ADB:

- Xem các điện thoại theo **trang**, mặc định **6 máy mỗi trang**, đổi được trên giao diện.
- Chọn điện thoại, nhập **một prompt**, chọn **số lượt chạy song song**, bấm **RUN**.
- Theo dõi trạng thái từng máy, dừng cả đợt, mở chi tiết từng phiên trong Workspace.

**"Số lượt chạy song song"** là số điện thoại tối đa chạy tác vụ cùng lúc trong một đợt. Mỗi máy được chọn chạy prompt **một lần**. Ví dụ chọn 10 máy, song song 3: lúc nào cũng tối đa 3 máy chạy, một máy xong thì máy đang chờ được chạy tiếp.

Ngoài phạm vi bản đầu:

- Điều khiển tay đồng loạt (một thao tác, nhiều máy làm theo).
- Chạy lặp nhiều lần trên cùng một máy.
- Mỗi máy một prompt hoặc một bộ dữ liệu riêng.
- Tự thử lại khi lỗi.
- Tải APK từ trình duyệt lên (xem P5).
- Tạo tương tác tự động trên mạng xã hội (lượt xem, bình luận, thích…). Tính năng này dành cho kiểm thử phần mềm.

## 2. Hiện trạng liên quan

| Thành phần | Hiện trạng | Ý nghĩa với plan |
|---|---|---|
| `TaskQueueService._dispatch_pending_tasks` | Mặc định mỗi máy một tác vụ, các máy khác nhau chạy song song, mỗi tác vụ một tiến trình | Dùng lại, không sửa bộ điều phối |
| `ARTEMIS_CONCURRENCY_MODE`, `ARTEMIS_MAX_CONCURRENT_TASKS` | Giới hạn **toàn server** | Không dùng làm số song song của đợt; nếu đang đặt thì phải hiển thị cảnh báo |
| `DeviceExecutionLock.reserve` | Tác vụ vào hàng đợi là **giữ chỗ FIFO** trên máy ngay lập tức | Mục đang chờ lượt song song **chưa được** đưa vào hàng đợi, nếu không sẽ chặn tác vụ khác trên máy đó |
| `admit_tasks` (`task_admission_service.py`) | Đường nhận tác vụ chung của `/api/run` và lịch; kiểm tra serial và khoá màn hình | Bộ điều phối đợt gọi hàm này với `require_explicit_device=True` |
| `_find_duplicate_submission` | Chặn gửi trùng trong 1 giây theo prompt **và** serial | Cùng prompt cho nhiều máy không bị coi là trùng |
| `_persist_terminal_session_status` | Ghi trạng thái cuối, đã có móc cho lịch (`schedule_repo.update_run_by_session`) | Thêm móc tương tự cho đợt chạy |
| `scheduler_service` + bảng trong `data_engine/storage.py` | Mẫu có sẵn cho vòng lặp nền và bảng SQLite | Làm theo mẫu này |
| `state.active_session_id`, `current_goal`, `current_process` | Chỉ lưu **một** tác vụ; bị ghi đè khi nhiều tác vụ cùng chạy | Rủi ro chính, kiểm ở P0 |
| `queue_items` | Chỉ nằm trong bộ nhớ | Server khởi động lại là mất hàng đợi |
| `HubViewer` `viewOnly` | Xem một máy, đi qua route không bao giờ gửi input | Dùng làm ô trong lưới |
| `MAX_VIEWERS = 12` | Tính chung mọi tab, mọi người xem | Giới hạn số ô đang stream |
| `GET /api/devices` | Trả serial, state, model, `is_busy`, `active_session_id` | Đủ cho danh sách máy |

## 3. Giao diện

Route mới `/phone-farm/`, thêm vào thanh điều hướng sau **Remote Phone**.

```
┌ Phone Farm ──────────────────────────────────────────────────────────┐
│ Prompt: [                                                          ] │
│ Profile [Flash ▾]   Song song [ 2 ]   Đã chọn 10/12      [ RUN ]     │
│ Đợt hiện tại: 3 xong · 1 lỗi · 2 đang chạy · 4 chờ     [ Dừng đợt ] │
├──────────────────────────────────────────────────────────────────────┤
│ [Chọn cả trang] [Chọn tất cả] [Bỏ chọn]      Máy mỗi trang [ 6 ▾ ]   │
│  ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐   │
│  │☑ model │ │☑ model │ │☐ model │ │  …     │ │        │ │        │   │
│  │ stream │ │ stream │ │ stream │ │        │ │        │ │        │   │
│  │đang chạy│ │chờ lượt│ │rảnh    │ │        │ │        │ │        │   │
│  └────────┘ └────────┘ └────────┘ └────────┘ └────────┘ └────────┘   │
│                      ‹ Trước   Trang 1/2   Sau ›                     │
└──────────────────────────────────────────────────────────────────────┘
```

### 3.1 Phân trang

- **Máy mỗi trang:** mặc định 6; chọn 1, 2, 4, 6, 8, 10 (đều trong trần `MAX_VIEWERS` = 12). Từ 900 px trở lên: 1, 2, 4 máy nằm một hàng; 6, 8, 10 máy chia hai hàng.
- Lưu lựa chọn ở `localStorage` (`aas.farm.pageSize`); lỗi đọc hoặc giá trị lạ thì dùng 6. Đọc trong effect để tránh lỗi hydration.
- Thứ tự máy ổn định theo serial, để ô không đổi chỗ sau mỗi lần cập nhật.
- **Chỉ trang đang xem mở stream.** Đổi trang thì gỡ ô cũ, đóng WebSocket rồi mới mở ô mới.
- Giảm số máy mỗi trang hoặc rút máy làm trang hiện tại vượt cuối thì về trang cuối.
- Lưới tự xuống hàng theo chiều rộng; điện thoại hẹp còn 1–2 cột.

### 3.2 Ô điện thoại

- Gồm checkbox, tên model, serial, trạng thái, màn hình `DeviceLiveView viewOnly`, và liên kết **Chi tiết** sang Workspace khi đã có phiên.
- Bấm **Điều khiển** mở trang Remote Phone với máy đó (máy đang chạy tác vụ vẫn chỉ xem).
- Công tắc **Hiện màn hình**: tắt thì ô chỉ hiện trạng thái, không stream. Tác vụ vẫn chạy bình thường.
- Quá 12 luồng toàn server thì ô báo `too_many_viewers` kèm nút thử lại, không ảnh hưởng đợt chạy.
- Máy `offline` hoặc `unauthorized` vẫn hiện, không chọn được, có nêu lý do.

### 3.3 Chọn máy và chạy

- Lựa chọn **giữ nguyên khi chuyển trang**. "Chọn tất cả" áp dụng cho mọi trang.
- **Song song:** số nguyên từ 1 đến số máy đã chọn, tối đa 20; mặc định 2. Hiện cảnh báo khi đặt trên 4, cho đến khi P4 đo xong.
- **Profile:** Flash (mặc định) hoặc Pro; Pro hiện thêm mức kiểm tra giống trang chủ.
- **RUN** bị khoá khi prompt trống hoặc chưa chọn máy.
- Bấm RUN hiện hộp xác nhận: số máy, số song song, profile, và nhắc rằng chi phí gọi mô hình tăng theo số máy.
- Mỗi lúc chỉ có **một đợt đang chạy** ở bản đầu. Khi đang có đợt, RUN bị khoá.
- Tải lại trang vẫn thấy đợt đang chạy, vì trạng thái nằm ở server.
- Văn bản giao diện có tiếng Anh và tiếng Việt (`catalogs.ts`).

## 4. Backend

### 4.1 Dữ liệu

Thêm hai bảng trong `artemis/data_engine/storage.py`:

```
farm_batches      id, goal, profile, verification_level, explorer_mode,
                  locked_app_package, max_parallel, status,
                  created_at, finished_at
farm_batch_items  id, batch_id, device_serial, position, status,
                  session_id, error, started_at, finished_at
```

Trạng thái mục:

| Trạng thái | Nghĩa |
|---|---|
| `waiting` | Chờ lượt song song hoặc chờ máy rảnh; chưa giữ chỗ trên máy |
| `dispatched` | Đã được hàng đợi nhận, đang chạy |
| `completed`, `failed`, `cancelled` | Trạng thái cuối lấy từ phiên |
| `rejected` | Không nhận được (máy khoá, mất kết nối…), có lý do |
| `interrupted` | Server dừng giữa chừng |

Trạng thái đợt: `running`, `stopping`, `finished`, `cancelled`, `interrupted`.

### 4.2 API

| Method và path | Việc |
|---|---|
| `POST /api/farm/batches` | Tạo đợt: `goal`, `device_serials[]`, `max_parallel`, `profile`, tuỳ chọn như `/api/run` |
| `GET /api/farm/batches/current` | Đợt đang chạy hoặc đợt gần nhất, kèm các mục và số đếm |
| `GET /api/farm/batches/{id}` | Chi tiết một đợt |
| `POST /api/farm/batches/{id}/stop` | Dừng đợt |

Kiểm tra đầu vào: `goal` không trống; `device_serials` không trùng, 1–50 phần tử, đều đang gắn; `1 ≤ max_parallel ≤ 20`. Đang có đợt chạy thì trả 409. Kiểm tra này và việc tạo đợt phải nằm trong cùng một khoá, để hai yêu cầu đồng thời không tạo hai đợt.

Quyền truy cập: **giống `/api/run`** (theo địa chỉ server lắng nghe, `server_access_allowed`, và `SameOriginBoundaryMiddleware`). Lưu ý: một yêu cầu tạo đợt khởi chạy được nhiều tác vụ tốn phí; khi server mở ra LAN thì người trong LAN cũng làm được.

### 4.3 Bộ điều phối đợt (`farm_batch_service.py`)

Vòng lặp nền chạy trong lifespan của server, đánh thức khi có sự kiện và tối đa mỗi 1 giây:

1. `đang_chạy` = số mục `dispatched`.
2. Khi `đang_chạy < max_parallel`, lấy mục `waiting` tiếp theo **có máy đang rảnh**. Máy bận vì việc khác thì bỏ qua, mục đó vẫn chờ và không chiếm lượt.
3. Gọi `admit_tasks([goal], device_serial=…, require_explicit_device=True, ingress="farm", …)` với `session_id` do server tạo và **ghi vào mục trước khi gọi**.
4. Nhận được thì đặt `dispatched`. Bị từ chối hoặc `AdmissionConflict` thì đặt `rejected` kèm lý do rồi làm tiếp máy khác. Một máy lỗi không dừng cả đợt.
5. Giãn cách giữa hai lần khởi chạy 3 giây (hằng số), để tránh dồn yêu cầu vào API mô hình cùng lúc.
6. Cập nhật trạng thái cuối qua móc trong `_persist_terminal_session_status`.
7. **Đối chiếu:** mục `dispatched` mà phiên không còn trong hàng đợi, không còn tiến trình và chưa có móc nào chạy thì đọc trạng thái phiên trong DB; không xác định được thì đặt `failed` kèm lý do. Việc này cần cho trường hợp huỷ tác vụ đang chờ (không đi qua móc), để lượt song song không bị kẹt.
8. Không còn mục `waiting` hay `dispatched` thì đóng đợt.

**Dừng đợt:** chuyển sang `stopping` trước (ngừng phát mục mới), đặt mục `waiting` thành `cancelled`, rồi gọi `stop_tasks(session_id=…)` cho **từng** phiên của đợt. **Không dùng `clear_all=True`**, để không dừng nhầm tác vụ ngoài đợt.

**Khởi động lại:** đợt còn dở được đánh dấu `interrupted`, các mục chưa xong thành `interrupted`. Không tự chạy lại.

**Dừng từ nơi khác:** người dùng dừng một phiên trong Workspace thì mục đó thành `cancelled`, đợt tiếp tục với máy còn lại. "Stop all" trong Workspace phải dừng cả đợt đang chạy; nếu không, bộ điều phối sẽ phát tiếp mục mới ngay sau đó.

### 4.4 "Completed" chưa chắc là "đạt"

**Đã xác định ở P0:** `completed` chỉ nghĩa là tác vụ chạy hết. Một phiên Pro `strict` có assert chắc chắn sai vẫn có trạng thái `completed`. Kết quả kiểm thử nằm ở `traces/<session_id>/run_outcome.json` (`tests.passed`, `failed`, `inconclusive`, `unchecked`, `failed_items`); admin console hiện không đọc file này.

Vì vậy mỗi mục của đợt có **hai trường tách nhau**: trạng thái chạy (mục 4.1) và `verdict`:

| `verdict` | Điều kiện |
|---|---|
| `passed` ("Đạt") | Pro, có `run_outcome.json`, `passed > 0` và `failed = inconclusive = unchecked = 0` |
| `failed` ("Không đạt") | `failed > 0`, hoặc trạng thái chạy là `failed` |
| `unverified` ("Chưa kiểm chứng") | Mọi trường hợp còn lại, gồm mọi phiên Flash `completed` (kết quả do tác nhân tự báo) và phiên không có file |

P1 thêm cột `verdict`, `verdict_detail` vào `farm_batch_items`, đọc file này trong móc trạng thái cuối (thiếu hoặc hỏng thì `unverified`, không suy ra "Đạt"). P3 hiện "Xong" cho trạng thái chạy và hiện `verdict` riêng, kèm assert bị sai.

## 5. Tải và chất lượng hình

- Bản đầu dùng cấu hình stream hiện tại (cạnh dài 1280, 60 fps, 8 Mbps) cho mọi ô.
- 6 ô mỗi trang là mức mặc định theo yêu cầu, **chưa được đo trên máy thật**.
- Nếu P4 cho thấy tải cao, làm **mức chất lượng thấp cho lưới** (đề xuất 480, 15 fps, 1 Mbps) bằng `PATCH /api/stream-settings` của hub:
  - Server tự gọi với các mức cố định. Proxy vẫn chặn trình duyệt gửi cấu hình.
  - Cấu hình áp theo máy: nếu cùng lúc có người xem lớn (Remote Phone) thì dùng mức cao, hết người xem lớn mới hạ xuống.
  - Đổi mức sẽ khởi động lại luồng hình. Cần kiểm chứng trên máy thật trước khi chọn cách này.
- **Video (chỉnh 27/11/2026 theo yêu cầu người dùng):** đợt chạy qua Phone Farm **mặc định không lưu video**; chỉ lưu khi tick **Lưu video** (không ghi nhớ giữa các lần mở trang). Đợt lưu giá trị ở `farm_batches.record_video` và truyền qua hàng đợi thành `--with-video-recording-tools` / `--without-video-recording-tools`, **ưu tiên hơn** `video_analyzer.enabled`. Không lưu video thì công cụ phân tích video cũng tắt. Chọn lưu mà server thiếu scrcpy hoặc ffmpeg thì từ chối (422). Tác vụ từ nơi khác không đổi. Các bài đo và kết quả P0–P4 trong tài liệu này chạy **trước** thay đổi, khi video được ghi theo cấu hình server (đang bật).
- **Lỗi có sẵn đã sửa khi làm tuỳ chọn video:** tiến trình tác vụ do server chạy nền tạo ra **không có console**, nên gửi CTRL_BREAK cho scrcpy lỗi `WinError 6` và mã **ép tắt** scrcpy, mất dữ liệu đang đệm. Bản ghi ngắn (khoảng 4–70 giây trong các phiên ngày 27/11) ra file 0 byte, trạng thái `failed`; bản ghi dài vẫn tạo được MP4 nhưng có thể thiếu đoạn cuối (chưa đo). Nay khi gửi trực tiếp lỗi, một tiến trình phụ gắn vào console của scrcpy rồi gửi tín hiệu (`unified_controller._stop_scrcpy`). Đã kiểm trên LDPlayer qua server chạy nền: mặc định không có video; bật **Lưu video** cho tác vụ vài giây ra `recording.mp4`, trang xem lại báo `ready`.

## 6. Các bước triển khai

### P0 — Kiểm chứng lõi chạy song song (chưa làm giao diện)

Viết script gọi `/api/run` cho 2 máy, rồi 4 máy, với prompt kiểm thử vô hại (ví dụ mở Cài đặt, vào "Giới thiệu điện thoại", đọc phiên bản Android).

Cần trả lời:

- Trạng thái, bước và log của hai phiên có bị trộn không?
- `/api/status`, `/api/stream/active`, Workspace hiển thị gì khi nhiều phiên cùng chạy?
- Dừng một phiên (theo `session_id`) có ảnh hưởng phiên khác không?
- Tiến trình này kết thúc có làm sai trạng thái đang chạy của tiến trình kia không?
- RAM và CPU mỗi tác vụ, có và không ghi video.
- Số yêu cầu mô hình mỗi phút, có gặp lỗi hạn mức không.
- Ý nghĩa của `completed` (mục 4.4).

**Đạt:** 4 tác vụ chạy xong, không trộn dữ liệu, dừng đúng phiên. Lỗi tìm được phải sửa trước P1.

Cần ít nhất 2 máy thật. Hai emulator dùng được để thử sớm nhưng không thay cho máy thật.

#### Kết quả P0 — lượt 1 (27/11/2026): **chưa đạt**

Thiết bị: Sony A204SO (USB) và các container redroid 14 trên một máy ảo, nối qua `adb connect`. Server đang chạy ở cổng 8009.

| Kiểm tra | Kết quả |
|---|---|
| Live View chỉ xem, 3 máy cùng lúc (Sony, `:5555`, `:5556`) | Cả 3 nhận được khung hình trong khoảng 15 giây, không máy nào rớt. Chưa đo tải |
| Hai tác vụ Flash song song (`:5555`, `:5556`) qua `/api/run` | **Chạy đồng thời thật**; cả hai kết thúc `failed` sau khoảng 6 phút (20 và 23 bước) vì mất thiết bị |
| Trộn dữ liệu | Không thấy mã đánh dấu hay serial của phiên kia trong bản ghi phiên và các bước. Chưa đối chiếu log trực tiếp trên giao diện |
| `/api/status` | `active_tasks` có đủ hai tác vụ; `session_id` cấp ngoài chỉ hiện **một** phiên trong cả 65 lần lấy mẫu có hai tác vụ |
| Tài nguyên | Tiến trình tác vụ: đỉnh khoảng 520 MB RAM cho hai tác vụ, CPU trung bình thấp. Không đại diện vì mất thiết bị và không ghi được video |
| Gọi mô hình | 28 và 30 lượt, khoảng 200 và 230 nghìn token mỗi phiên. Không thấy lỗi hạn mức. Số của phiên lỗi, không dùng để ước tính chi phí |
| Khi tác nhân báo không làm được | `report_task_status('failed')` cho trạng thái phiên `failed` (trả lời một phần mục 4.4; chưa kiểm trường hợp Pro có assert thất bại) |
| Dừng riêng một phiên; chạy 3–4 máy | **Chưa thử** |

**Nguyên nhân mất thiết bị:** `adb.exe` (ADB server 37.0.1) tự huỷ lúc hai tác vụ cùng bật ghi màn hình. Windows ghi lỗi `0xc0000409` của đúng tiến trình đó; dòng cuối trong `adb.log` là `FATAL ... disallowed connect to tcp:27183 from <máy :5555>`. 27183 là cổng kênh `adb reverse` mặc định của scrcpy. Server ADB mới không nhớ các thiết bị đã `adb connect`, nên cả hai tác vụ mất máy.

**Đã sửa:** `build_scrcpy_record_command` thêm `--force-adb-forward` (Live View của hub vốn đã dùng kênh forward). Unit test của file ghi hình đạt (22/22). Bật ghi đồng thời trên Sony và `:5556`: 6/6 lượt ghi được. **Giới hạn:** với cặp máy này, lệnh cũ cũng không crash trong 6 lượt, nên **chưa chứng minh được** bản sửa chặn lỗi. Việc xung đột kênh reverse là suy luận từ log, chưa tái hiện.

**Còn lại:**

- Sau khi bật ghi thử, `:5556` cũng chuyển offline như `:5555`, `:5557`, `:5558`: cổng TCP vẫn mở nhưng ADB trong container không trả lời. Nguyên nhân chưa xác định. Trước đó máy ảo (4 vCPU, 8 GB) chỉ còn khoảng 220 MB swap và không có AVX.
- API trả **403 "Please subscribe to model"** cho `gpt-5.6-luna` (tóm tắt bước, nên các bước không có tóm tắt) và `gemini-3.5-flash-lite` (Hopper). Cần đổi mô hình trong `config/artemis.jsonc` hoặc đăng ký thêm cho khoá API.
- Phone Farm cần tính trường hợp ADB server khởi động lại: thiết bị TCP phải được `adb connect` lại.
- Chạy lại lượt 2, rồi 3–4 máy, khi có ít nhất 2 thiết bị ổn định.

#### Kết quả P0 — lượt 2 (27/11/2026): **đạt tới 3 máy, chưa thử 4**

Sau khi khởi động lại container. Mọi thành phần gọi LLM (trừ Object Detector) dùng `deepseek-v4.1-flash`. Profile Flash, có ghi video, prompt chỉ đọc "About phone".

**Sửa thêm cho lỗi ghi hình:** chỉ `--force-adb-forward` là **chưa đủ**. Trên đúng cặp redroid, hai scrcpy khởi động cùng lúc vẫn tranh cổng 27183 trên PC (`listener 'tcp:27183' not found`, một bản ghi hỏng). Đã thêm cổng riêng cho mỗi bản ghi (`--port=<cổng trống>`). Sau đó 10/10 lượt ghi đồng thời trên `:5555` + `:5556` đạt, ADB server không chết. Đây là bằng chứng cho giả thuyết xung đột cổng ở lượt 1. Riêng crash `adb.exe` chỉ gặp một lần, chưa tái hiện lại được.

| Bài | Kết quả |
|---|---|
| 2 máy (`:5555`, `:5556`) | Cả hai `completed`: 14 giây (máy đang mở sẵn trang cần đọc; đã kiểm ảnh) và 150 giây |
| 3 máy (Sony, `:5555`, `:5556`), từ màn hình chính | 3/3 `completed` sau 65, 139, 253 giây; 8, 10, 20 bước |
| Độ đúng | Phiên bản Android và model của các phiên `completed` ở bài 3 máy khớp `getprop` |
| Dừng một phiên theo `session_id` | Phiên bị dừng `cancelled`; phiên còn lại vẫn `completed`. Sau đó server rảnh, không còn tiến trình tác vụ hay scrcpy |
| Mất thiết bị, lỗi 403, lỗi 429 | Không gặp |
| Trộn dữ liệu | Không thấy mã đánh dấu hay serial phiên khác trong bản ghi phiên và các bước |
| RAM tiến trình tác vụ | Đỉnh 494–512 MB cho 2 tác vụ, 783 MB cho 3 (khoảng 260 MB mỗi tác vụ). Suy tuyến tính cho 10 tác vụ khoảng 2,6 GB, **chưa đo**. Chưa đo CPU/RAM của server |
| Gọi mô hình, bài 3 máy | 15, 19, 39 lượt; khoảng 113, 146, 326 nghìn token. Tổng khoảng 17 lượt/phút trong lúc chạy. Cùng một prompt mà chi phí chênh gần 3 lần giữa các máy |
| `/api/status` | `session_id` cấp ngoài vẫn chỉ hiện một phiên khi nhiều phiên chạy |

Trên một máy redroid, mở ứng dụng bằng `manage_app` có lúc quá thời gian 15 giây, tác nhân phải tự mở bằng thao tác vuốt, chạm. Máy ảo chạy redroid chỉ còn khoảng 240 MB swap trống.

**Chưa kiểm:** 4 máy (`:5557`, `:5558` offline); log trực tiếp trên Workspace khi nhiều phiên chạy; so sánh có và không ghi video; ý nghĩa trạng thái khi Pro có assert thất bại.

#### Kết quả P0 — lượt 3 (27/11/2026), 4 máy LDPlayer: **đạt tiêu chí P0**

4 máy ảo LDPlayer (`emulator-5554/5556/5558/5560`, Android 14, 720×1280) chạy **trên cùng PC với server**. Đây là máy ảo, **không thay cho nghiệm thu trên 4 máy thật**.

| Bài | Kết quả |
|---|---|
| Ghi màn hình đồng thời 4 máy | 8 lượt, 32/32 bản ghi đạt; ADB server không chết |
| 4 tác vụ Flash song song | 4/4 `completed` sau 153–301 giây (22–43 bước). Android và model từng máy báo khớp `getprop` |
| Trộn dữ liệu | Bản ghi phiên và các bước không chứa mã hay serial phiên khác. Mở 4 luồng `/api/stream/{id}` cùng lúc (667–1127 sự kiện mỗi luồng): không sự kiện nào mang `session_id` khác (sự kiện không có mã bằng số `keep-alive`) |
| Dừng đúng phiên | Dừng lần lượt 4 phiên: mỗi lần chỉ phiên được chọn `cancelled`, phiên còn lại vẫn chạy. Cuối cùng server rảnh, không còn tiến trình sót |
| Assert sai trên Pro `strict` | Phiên `completed`; `run_outcome.json` ghi `passed=6, failed=1` (mục 4.4). 273 giây theo dõi sau khi gửi, 67 lượt gọi, khoảng 779 nghìn token |
| Tiến trình tác vụ (4 Flash) | Đỉnh 1052 MB (khoảng 260 MB mỗi tác vụ); CPU cộng dồn trung bình 21%, đỉnh 80% của một luồng CPU |
| Server | CPU trung bình 16%, đỉnh 29% của một luồng (không mở Live View). RAM chưa đo tin cậy |
| scrcpy | 4 tiến trình, tổng đỉnh 41 MB |
| Máy ảo | Trước bài thử, 4 máy LDPlayer dùng khoảng 8,1 GB RAM; PC còn trống khoảng 12/32 GB. Suy tuyến tính, 10 máy ảo cần khoảng 20 GB, **chưa đo** |
| Gọi mô hình, 4 Flash | 230 lượt trong khoảng 5 phút (trung bình khoảng 46/phút), khoảng 1,75 triệu token (306–704 nghìn mỗi máy). Không gặp 403/429 |

**Chưa kiểm ở P0:** hiển thị trên giao diện Workspace khi nhiều phiên chạy (mới kiểm ở mức API; `/api/status` vẫn chỉ có một `session_id` cấp ngoài); so sánh có và không ghi video; 4 máy thật.

**Đã sửa sau lượt 3 — gắn cứng Google.** Trong lượt 3, nén lịch sử (`step_capsule`) và rà kế hoạch của Pro (`Planner async validation`) tạo client Google nên luôn lỗi khi không có khoá; đổi `chunking.model` không chuyển được nhà cung cấp (ghi chú "dùng `deepseek-v4.1-flash`" ở lượt 2 khi đó không đúng cho phần nén lịch sử). Nay:

- `planner_validation` và `validator_pixel_safety_net`: cấu hình Google giữ mặc định `gemini-3.5-flash-lite`; nhà cung cấp khác dùng mô hình của vai trò summarizer, temperature 0. Mục ghi đè `nodes.<tên>` trước đây bị bỏ qua, nay có hiệu lực.
- Nén lịch sử: dùng Google khi summarizer là Google, hoặc `chunking.model` là Gemini và có khoá Google; còn lại chạy trên nhà cung cấp đã cấu hình (tên Gemini được thay bằng mô hình của summarizer). Fallback theo cấu hình fallback.
- Flash không còn âm thầm chuyển sang `gemini-2.5-flash` khi không có khoá Google; lỗi gốc được giữ.

Đã kiểm: unit test mới (`tests/unit/test_configured_provider_helpers.py`); bộ pytest không có lỗi mới; gọi thật bằng `deepseek-v4.1-flash` cho nén lịch sử (qua kiểm tra capsule) và rà kế hoạch (structured output). **Chưa** chạy lại cả tác vụ Pro trên thiết bị, và chưa gọi thật bước kiểm tra an toàn bằng ảnh.

**Lỗi còn mở, không làm tác vụ thất bại:**

- Trên LDPlayer, `manage_app` mở Settings hay quá thời gian 15 giây (launcher `com.ldmnq` vẫn ở trước), tác nhân phải tự mở bằng thao tác, tốn thêm bước. Chưa rõ nguyên nhân.

### P1 — Backend đợt chạy

Bảng, repository, `farm_batch_service`, router, schema, móc trạng thái cuối, đăng ký vòng lặp trong lifespan, xử lý "Stop all".

**Đã làm.** `farm_repository.py`, `farm_verdict.py`, `farm_batch_service.py`, `schemas/farm_schema.py`, `routers/farm.py`; hai bảng trong `storage.py`, kèm chỉ mục duy nhất để cả database chỉ có một đợt đang chạy; móc `_notify_phone_farm` trong `task_queue_service.py` (lỗi của Phone Farm không ảnh hưởng hàng đợi).

Khác hoặc bổ sung so với thiết kế:

- Sau khi `admit_tasks` trả về, nếu đợt không còn `running` (vừa bị "Stop all") thì dừng ngay phiên vừa nhận.
- ADB trả danh sách **rỗng** (ví dụ đang khởi động lại) thì chờ, không đánh `rejected` hàng loạt.
- **Khi server đang tắt**, kết quả lỗi hoặc huỷ không được ghi và vòng lặp không đối chiếu. Chạy thật cho thấy nếu không làm vậy, máy bị tắt giữa chừng thành `failed` / "Không đạt" thay vì `interrupted`. Tác vụ thật sự hoàn thành trong lúc tắt vẫn được ghi.
- Mục `failed` luôn có lý do, lấy từ cuối log: lời giải thích của tác nhân, hoặc dòng ngoại lệ khi tiến trình chết.

### P2 — Tab Phone Farm: lưới và phân trang

Route `app/phone-farm/page.tsx`, `features/phone-farm/`, mục điều hướng, `_NEXT_ROUTES` trong `server.py`, văn bản hai ngôn ngữ, chọn máy, số máy mỗi trang, ô xem.

**Đã làm** đủ mục 3. "Hiện màn hình" có cả công tắc chung và công tắc từng ô. Thiết bị thuộc đợt gần nhất mà đã mất kết nối vẫn giữ ô để xem kết quả. Về `too_many_viewers`: thư viện xem hình tự thử lại **âm thầm** khi bị từ chối, nên `/api/device-hub-status` trả thêm `viewers` và `max_viewers`; ô chưa có hình sau 4 giây mà server đã đủ luồng thì báo lỗi kèm **Thử lại**.

### P3 — Chạy đợt

Ô prompt, profile, số song song, RUN, hộp xác nhận, tiến độ, Dừng đợt, liên kết Workspace. Cập nhật bằng cách hỏi lại server mỗi 2 giây; chuyển sang sự kiện đẩy nếu cần.

**Đã làm.** Test phát hiện và đã sửa: form có `max` bằng số máy đã chọn, nên với giá trị mặc định 2 mà chỉ chọn 1 máy, trình duyệt **âm thầm chặn nút RUN**; form nay dùng `noValidate` và trang tự giới hạn số.

#### Kiểm trên thiết bị thật (27/11/2026)

| Bài | Kết quả |
|---|---|
| Qua giao diện: 5 thiết bị, song song 2, prompt chỉ nhìn màn hình | Số tác vụ đồng thời cao nhất đúng 2; tải lại trang vẫn thấy tiến độ; mỗi máy đúng một kết quả; trang không mở kênh điều khiển. 4 máy ảo `completed`; Sony `failed` do tiến trình chết lúc khởi động (xem dưới) |
| Dừng đợt khi có tác vụ ngoài đợt đang giữ một máy | Đợt thứ hai bị từ chối 409; máy bận ở `waiting` và không có phiên; dừng đợt chỉ huỷ phiên của đợt, tác vụ ngoài đợt vẫn chạy |
| `/api/stop?all=true` giữa đợt | Đợt `cancelled`; 20 giây sau không có gì chạy hay chờ; máy đang chờ không hề được khởi chạy |
| Tắt rồi bật lại server giữa đợt (sau khi sửa) | Cả 3 mục `interrupted`; không chạy lại; không còn tiến trình sót |
| Pro, assert đúng / assert sai (không điều hướng) | **Đạt** / **Không đạt** (nêu đúng assert sai); khoảng 48 và 37 nghìn token; không còn lỗi client Google |
| Liên kết Chi tiết, Điều khiển | Mở đúng phiên trong Workspace; mở Remote Phone với đúng máy |
| 3 tab × 5 màn hình (15 yêu cầu) | Server giữ 12; 3 ô báo `too_many_viewers`; đóng một tab rồi Thử lại thì đủ 5 hình |

**Lỗi `sqlite3.OperationalError: disk I/O error`:** một tiến trình tác vụ chết khi chạy `PRAGMA journal_mode=WAL` trên kho cài đặt (ổ còn 94 GB). **Không tái hiện được** (hơn 270 nghìn lượt mở từ 8 tiến trình trên bản sao nhỏ), nên nguyên nhân chưa rõ. Đã thêm thử lại có giới hạn chỉ ở bước mở kết nối. Không gặp lại trong các bài sau, nhưng đó không phải bằng chứng đã hết lỗi.

### P4 — Đo tải và tài liệu

**Phạm vi đã chỉnh (27/11/2026, theo quyết định của người dùng):** **bỏ** bài đo với nhiều máy hơn (8 và 10) và bài chạy tác vụ AI liên tục (30 phút mỗi mức). Thay bằng **một bài thử nhanh trên 5 máy với tác vụ đơn giản** (mở Google Maps bản web, tìm quán cà phê gần đây). Phạm vi cũ là 2 → 4 → 8 → 10 máy, mỗi mức ít nhất 30 phút.

- Bài thử nhanh 5 máy.
- Ghi số đo tải đã thu được (CPU, RAM, băng thông, lỗi hạn mức).
- Từ số đo, chốt mặc định và ngưỡng cảnh báo song song; quyết định có làm mức chất lượng thấp không.
- Cập nhật `README.md` và `README_VI.md` cùng lúc.

#### Bài thử nhanh: 5 máy chạy cùng lúc, Google Maps bản web

Qua giao diện Phone Farm: chọn cả 5 thiết bị (4 máy ảo LDPlayer, 1 điện thoại Sony), song song 5, Flash. Prompt: mở Google Maps bản web, tìm "quán cà phê gần đây", không đăng nhập, không cấp quyền vị trí, không đặt chỗ hay đánh giá. Script đặt giới hạn 8,5 phút rồi bấm **Dừng đợt**.

| Kết quả | |
|---|---|
| Số tác vụ cùng chạy | Cao nhất **5**; khởi chạy cách nhau khoảng 3 giây; trang không có lỗi |
| Hoàn thành | **4/5** `completed` (kể cả Sony), xong sau khoảng 110, 210, 330 và 490 giây |
| Chưa xong | `emulator-5558` bị dừng ở giới hạn thời gian; lúc đó đã tới trang kết quả (đang ở chế độ bản đồ) nhưng chưa báo cáo. Dừng đợt hoạt động đúng |
| Đối chiếu | Tên quán trong báo cáo của các máy ảo `completed` khớp màn hình thật. Một máy ghi sai số nhà ("E6", màn hình ghi "E8"). Màn hình Sony không chụp |
| Kết quả kiểm thử | Cả 5 "Chưa kiểm chứng" (Flash tự báo cáo) |
| Lỗi 429, mất thiết bị, `disk I/O error` | Không gặp |
| Chi phí | 363 lượt gọi mô hình, khoảng **2,97 triệu token** (Sony khoảng 249 nghìn; máy ảo 452–833 nghìn). Thao tác trên trình duyệt web trong máy ảo tốn nhiều bước (29–47 lượt công cụ; Sony 15) |

Kết quả tìm kiếm "gần đây" dựa trên vị trí Google tự ước đoán, vì quyền vị trí không được cấp theo prompt.

#### Số đo tải (27/11/2026)

Cấu hình: PC Ryzen 5 5600GE, 32 GB, chạy cả server, 4 máy ảo LDPlayer **và** trình duyệt đo (Chrome headless). Mở qua IP LAN (đường MSE). Khi chỉ xem, 4 máy ảo được cuộn Cài đặt liên tục để có hình chuyển động; Sony chỉ được xem. CPU tính theo **% một luồng**, riêng "PC" là % toàn bộ 12 luồng. RAM trong bảng là mức cao nhất.

| Bài | Thời gian | Server CPU / RAM | Hub CPU / RAM | Trình duyệt CPU / RAM | Máy ảo CPU | PC CPU | Video |
|---|---|---|---|---|---|---|---|
| Xem 2 ô | 3,8 phút | 9% / 225 MB | 3% / 102 MB | 71% / 1,2 GB | 301% | 41% | 7,6 Mbps |
| Xem 4 ô | 3,9 phút | 17% / 118 MB | 6% / 79 MB | 121% / 1,4 GB | 645% | 81% | 9,7 Mbps |
| Xem 5 ô | **30,4 phút** | 19% / 195 MB | 7% / 143 MB | 132% / 1,5 GB | 661% | 85% | 9,3 Mbps |
| 4 tác vụ + xem 5 ô, **trước khi sửa** | 5,0 phút | **195% (đỉnh 267%)** / 252 MB | 3% | 62% | 209% | 54% | 0,8 Mbps |
| 4 tác vụ + xem 5 ô, sau khi sửa | 2,5 phút | 105% (đỉnh 109%) / 220 MB | 5% / 113 MB | 60% / 1,4 GB | 217% | 48% | 1,0 Mbps |

- **Bài 30 phút:** cả 5 ô ở trạng thái `streaming` trong 183/183 lần lấy mẫu; không ô nào đứng quá một khoảng lấy mẫu (10 giây). RAM server, hub, trình duyệt không tăng đáng kể.
- **Chỉ chạy tác vụ** (không mở trang): lấy từ P0 lượt 3, 4 tác vụ Flash: server trung bình 16%, tiến trình tác vụ khoảng 260 MB mỗi cái. Bài đó không đo CPU toàn PC.
- Sau khi sửa: 103 lượt gọi mô hình, khoảng 668 nghìn token, **không có 429**. Tiến trình tác vụ đỉnh 1,0 GB.
- **GPU Video Decode luôn 0%:** Chrome headless không dùng bộ giải mã phần cứng, nên **chưa đo được** phần này cho trình duyệt thật.

**Lỗi tải tìm được và đã sửa.** `WorkspaceProvider` (dùng ở mọi trang console, có từ trước Phone Farm) tải lại `/api/status` và `/api/sessions` (khoảng 475 KB, 0,8 giây xử lý) sau **mỗi** sự kiện trực tiếp, không chờ lần trước. Nhiều tác vụ song song làm yêu cầu chồng nhau: server dùng 2 nhân, 136 luồng, một API chờ 62 giây. Nay mỗi tab chỉ có một lần tải đang chạy, cách nhau ít nhất 2 giây; sự kiện đến trong lúc đó được gộp vào một lần tải sau. Sau khi sửa trang gọi `/api/sessions` khoảng 2,7 giây một lần. **Còn lại:** server vẫn dùng khoảng một nhân khi vừa chạy 4 tác vụ vừa mở trang; mỗi tab console mở thêm cũng tải riêng, chưa đo nhiều tab trong lúc chạy.

**Quyết định từ số đo:**

- Mặc định **6 máy mỗi trang** và **song song 2**; giữ cảnh báo **trên 4**: 5 tác vụ đồng thời mới chạy trong một bài ngắn, chưa chạy dài.
- **Chưa làm mức chất lượng thấp cho lưới.** Phía Artemis còn nhẹ khi xem 5 ô (server 19%, hub 7%, khoảng 9 Mbps). Điểm nghẽn đo được là **máy ảo chạy trên cùng PC** (trung bình 85% toàn PC với 4 máy ảo có hình chuyển động). Hạ chất lượng có thể giảm một phần tải mã hoá trong máy ảo nhưng **chưa đo**. Xem lại khi có 8–12 điện thoại thật hoặc muốn chạy thêm máy ảo.
- Trên PC này **không nên chạy hơn 4 máy ảo** cùng Artemis: RAM đã khoảng 23–24/32 GB và CPU gần đầy khi hình chuyển động.

**Ngoài phạm vi sau khi chỉnh, chưa đo:** mức 8 và 10 máy; chạy tác vụ AI liên tục (hai bài xem 30 phút ở 2 và 4 ô đang chạy dở cũng đã dừng). **Chưa kiểm:** 4 điện thoại thật; GPU decode trên trình duyệt thật; ghi video bật/tắt; xem từ một máy khác qua mạng. Phone Farm không công bố hỗ trợ quá **5 thiết bị / 5 tác vụ đồng thời** đã thử.

### P5 — Mở rộng (làm sau, nếu cần)

Chọn file APK để cài trước khi chạy (`app_path` hiện là đường dẫn trên server và chưa có chức năng tải file lên); ô chọn ứng dụng cần khoá; chạy lại riêng máy lỗi; lịch sử đợt và báo cáo xuất file.

## 7. Kiểm thử

**Python (pytest, hàng đợi giả):**

- Không bao giờ quá `max_parallel` mục `dispatched`, kể cả khi nhiều sự kiện kết thúc đến cùng lúc.
- Mục `waiting` không tạo giữ chỗ thiết bị.
- Máy bận hoặc bị từ chối không chặn các máy khác.
- Dừng đợt chỉ dừng phiên của đợt; không phát thêm mục sau khi bấm dừng.
- "Stop all" dừng được cả đợt.
- Huỷ tác vụ đang chờ không làm kẹt lượt.
- Khởi động lại đánh dấu `interrupted`.
- Hai yêu cầu tạo đợt đồng thời: đúng một yêu cầu thành công.
- Đầu vào sai bị từ chối.

**Vitest:** mặc định 6 máy mỗi trang, đổi và nhớ lựa chọn, chọn máy giữ qua trang, chỉ trang hiện tại có viewer, trang vượt cuối được kéo về, RUN bị khoá đúng lúc, xác nhận gửi đúng payload.

**Playwright:** thêm thiết bị giả vào `serve-acceptance.py`, chạy luồng chọn → RUN → tiến độ → dừng; kiểm tra bề ngang điện thoại không tràn trang.

**Thiết bị thật:** P0 và P4. Mục chưa thử được phải ghi rõ trong tài liệu này.

## 8. Tiêu chí hoàn thành

| Tiêu chí | Kết quả |
|---|---|
| Tab Phone Farm chia trang, mặc định 6 máy, đổi được và được nhớ | Đạt (Vitest, Playwright) |
| Nhập prompt, chọn máy, chọn số song song, RUN; số tác vụ cùng chạy không vượt số đã chọn | Đạt (pytest; chạy thật 5 thiết bị song song 2; đợt 4 máy ảo song song 4) |
| Mỗi máy được chọn có đúng một kết quả cuối, kèm lý do nếu không chạy được | Đạt (pytest; chạy thật). Lý do cho phiên `failed` được thêm sau khi chạy thật lộ ra thiếu; đã kiểm trên log thật của phiên đó |
| Dừng đợt không ảnh hưởng tác vụ ngoài đợt | Đạt (pytest; chạy thật) |
| Tải lại trang không mất tiến độ | Đạt (Playwright; chạy thật) |
| Chạy thật trên số máy được công bố; chưa đủ máy thì ghi đúng số đã thử | **Đã thử tối đa 5 thiết bị** (4 máy ảo + 1 điện thoại) và **5 tác vụ đồng thời** (bài ngắn). Không công bố hỗ trợ mức cao hơn |
| Test, lint, build, giới hạn dung lượng; rà sáu file theo `AGENTS.md` | Đạt theo mục 8.1; việc rà trước khi push thực hiện lúc push |

### 8.1 Kiểm tra tự động

- pytest: `tests/unit/admin_console/test_phone_farm.py` bao các trường hợp của mục 7, thêm trường hợp tắt server, lý do lỗi và kết quả kiểm thử; `tests/unit/test_sqlite_open_retry.py`. Đã thử cố ý làm hỏng ba chỗ (bỏ trần song song, bỏ kiểm tra lại sau khi nhận tác vụ, bỏ đối chiếu): test đều báo lỗi.
- Vitest: `tests/phone-farm.test.tsx`, thêm test giới hạn luồng và test tải lại có giới hạn của `WorkspaceProvider`.
- Playwright: `tests/acceptance/phone-farm.spec.mjs` với thiết bị giả trong `serve-acceptance.py`, gồm bề ngang 360 px. Chạy bằng Chrome cài sẵn vì máy này thiếu trình duyệt đi kèm Playwright.

## 9. Rủi ro

| Rủi ro | Cách giảm |
|---|---|
| Server chỉ giữ một tác vụ "đang hoạt động" | P0 kiểm trước; thao tác của đợt luôn kèm `session_id` |
| Hết hạn mức API mô hình | Giãn cách khởi chạy, mặc định song song thấp, hiện lỗi theo từng máy |
| Chi phí tăng theo số máy | Hộp xác nhận, mỗi lúc một đợt, không tự thử lại |
| PC quá tải khi vừa chạy vừa xem | Công tắc tắt màn hình, chỉ stream trang hiện tại, đo ở P4 |
| Prompt có hành động phá huỷ chạy trên mọi máy | Xác nhận trước khi chạy; nên dùng máy và tài khoản test |
| Các máy đi đường khác nhau với cùng prompt | Prompt có tiêu chí đạt rõ ràng; dùng Pro kèm kiểm tra mốc khi cần kết luận |
| Máy tự khoá màn hình giữa đợt | Hiện lý do `rejected`; hướng dẫn bật "Luôn bật màn hình khi sạc" |

## 10. Câu hỏi còn mở

Bản đã làm dùng cách hiểu và phạm vi ở mục 1; các câu dưới vẫn chờ người dùng trả lời cho bản sau.

1. "Số lượt chạy song song" đang hiểu là số máy chạy cùng lúc. Có cần thêm **số lần lặp** trên mỗi máy không?
2. Số điện thoại thực tế dự kiến và số máy có sẵn để thử P0, P4?
3. Có cần chọn APK ngay ở bản đầu (đưa P5 lên sớm) không?
4. Mỗi máy có cần tài khoản test hoặc dữ liệu riêng trong prompt không?
