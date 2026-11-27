# Kế hoạch: Chuyển toàn bộ Live View và Remote Phone sang `expo-device-hub`

Trạng thái: **P1–P5 đã triển khai và nghiệm thu trên Windows 10 với một máy thật; còn mục chưa kiểm (xem §7.1). Chưa commit.** Phạm vi nền tảng: thiết bị Android (máy thật và emulator).

Khi triển khai xong, tài liệu này thay thế phần transport hình/điều khiển trong [remote-phone-control-plan.md](remote-phone-control-plan.md) (§3.2, §3.3, §4) và [workspace-android-live-view-plan.md](workspace-android-live-view-plan.md) (§4). Quy tắc chọn thiết bị, trạng thái UI và bảo mật còn lại vẫn áp dụng, trừ khi mục dưới đây nói khác.

## 1. Mục tiêu và phạm vi

### Mục tiêu

- Mọi hình **trực tiếp** từ điện thoại trên web đi qua `expo-device-hub` (H.264 từ scrcpy) thay cho `screencap` + MJPEG.
- Remote Phone gửi thao tác theo thời gian thực (`down` / `move` / `up`) trên WebSocket thay cho REST + `adb shell input`.
- Giữ nguyên ranh giới bảo mật của console và quy tắc "thiết bị đang chạy tác vụ thì chỉ xem".
- Gỡ pipeline cũ sau khi bản mới đạt tiêu chí nghiệm thu.

### Trong phạm vi

| Bề mặt | Hiện tại | Sau khi chuyển |
|---|---|---|
| Trang `/remote/` – hình | `GET /api/remote/stream` (MJPEG) | `DeviceScreen` qua proxy hub |
| Trang `/remote/` – điều khiển | `POST /api/remote/input/{tap,swipe,text,key}` | WebSocket qua proxy hub |
| Workspace – tab **Live** | `<img src="/api/stream/device-live">`, backend tự chọn thiết bị đầu tiên | `DeviceScreen` **chỉ xem**, đúng `device_serial` của phiên |
| `GET /api/stream/device-state` | Trả `live_stream_url` MJPEG | Gỡ, hoặc bỏ trường `live_stream_url` (xem P5) |

### Ngoài phạm vi

- Tab **Steps** và **Replay**, ảnh trace, video ghi lại phiên.
- Đường quan sát và điều khiển thiết bị của agent (Flash/Pro, MCP `mobile_get_device_state`, `artemis/controllers`, `artemis/drivers`).
- iOS simulator (`serve-sim`). Console chạy hub với `--platform android`.
- Dashboard có sẵn của hub, cùng các tính năng cài app, logcat, quyền, GPS, camera, quay màn hình, mô hình 3D.
- Âm thanh.

## 2. Hiện trạng đã xác minh

### 2.1 ARTEMIS

| Thành phần | Hiện trạng |
|---|---|
| `apps/admin_console/services/device_stream_service.py` | `adb exec-out screencap -p` → Pillow thu nhỏ → MJPEG |
| `apps/admin_console/services/device_input_service.py` | Mỗi thao tác: liệt kê thiết bị, kiểm tra khoá, (`wm size` với tap/swipe), `adb shell input`. Text Unicode đi qua ADBKeyboard |
| `apps/admin_console/routers/remote.py`, `routers/stream.py` | Các endpoint ở §1. Stream xem chỉ kiểm tra serial tồn tại; input kiểm tra `_require_server_bound_request` |
| `apps/admin_console/core/security.py` | `SameOriginBoundaryMiddleware` đã kiểm tra Host/Origin cho cả scope `websocket` |
| `apps/showcase_next` | Next.js 15 static export, React 19 |
| `pyproject.toml` | Đã có `httpx`, `websockets`, `uvicorn[standard]` |

Đo trên Sony A204SO qua USB (5 lần mỗi lệnh): `screencap -p` 354–458 ms, `wm size` 93–119 ms, khởi chạy `input` không tham số 96–117 ms.

Theo mã của `remote-page.tsx`, `onClick` chạy cùng `onPointerUp`, nên kéo hoặc giữ lâu có thể kèm thêm một tap thừa (chưa tái hiện trên máy). Phần này được viết lại ở P3.

### 2.2 `expo-device-hub` 0.26.1

Đã chạy thử trên Windows 10, Node 24.18.1, bind `127.0.0.1`, có `--require-token`, với Sony A204SO (Android 14). Chỉ xem hình, không gửi thao tác.

| Kiểm tra | Kết quả |
|---|---|
| Khởi động đến khi `/readyz` trả 200 | 471 ms (một lần đo) |
| `GET /api/devices` không token / có header Bearer | 401 / 200. Máy Sony hiện trong mảng `emulators` với `physical: true`, `supported: true` |
| `GET /vendor/serve-emu/api?device=…` | `streamMode: scrcpy`, `inputSource: scrcpy`, `codec: h264`, kích thước 548×1280 |
| WebSocket `/vendor/serve-emu/ws?device=…&frame-meta=1` với header Bearer | Gói đầu sau 247 ms, header magic `SEMU` (`53454d55`) |
| Cùng WebSocket, token đặt ở query `?token=` | Đóng mã 1008 `Unauthorized` |
| Màn hình đứng yên | Rất ít khung (scrcpy chỉ gửi khi hình thay đổi). **Không dùng FPS lúc đứng yên để đánh giá** |
| Gọi `/api?device=…` khi chưa có viewer | Capture khởi động dù `clients: 0` |
| Chạy đồng thời với hub của ứng dụng khác trên cùng máy | Cả hai chạy được trong lần thử |
| Tắt cứng tiến trình hub (`kill` trên Windows) | scrcpy trên điện thoại của hub thử đã thoát; sau hai lần thử còn hai mục `adb forward` không có client, nhiều khả năng do hub thử để lại |

Đọc từ mã và tài liệu của gói:

- Hub (`expo-device-hub`) theo giấy phép MIT; `serve-emu` đi kèm theo Apache-2.0. Phụ thuộc runtime có `sharp` (Apache-2.0, Node ≥ 20.9) và `node-datachannel` (MPL-2.0, module native). Bản cài đo được khoảng 79 MB.
- **Đính chính khi triển khai:** gói npm **không** kèm `scrcpy-server` 4.0. Hub tải nó từ GitHub (hoặc mirror) ở lần chạy đầu mà **không kiểm tra hash**, rồi chạy trên điện thoại. ARTEMIS thêm `prepare.mjs` để tải và kiểm SHA-256 theo `SHA256SUMS.txt` của scrcpy v4.0; supervisor và `doctor` từ chối chạy hub nếu file thiếu hoặc sai.
- WebSocket nhận JSON: `touch` (`action`, `x`, `y` chuẩn hoá 0..1, `pointerId`), `tap`, `swipe`, `key`, `text`, `back`, `home`, `recents`, `power`, `reset-video`.
- Cùng một kết nối WebSocket mang cả **video và điều khiển**.
- Server bỏ khung đến keyframe kế tiếp khi client tồn đọng quá 512 KB, đóng client khi quá 16 MB; các `move` dồn trong hàng đợi được gộp.
- Hub còn có các route HTTP nguy hiểm: cài app, nhập file, xoá dữ liệu app, cấp quyền, logcat, tắt AVD…

### 2.3 `@expo/hub-client` 1.14.1

Gói React chính thức, đã phát hành trên npm, giấy phép MIT.

- `peerDependencies`: React ≥ 18. `three` và `three-mesh-bvh` là tuỳ chọn, chỉ cần cho entry `/models`.
- Cung cấp `DeviceClientProvider`, `useDeviceClient`, `useDeviceScreenClient`, `DeviceScreen`, `displayScreen`.
- Giải mã bằng WebCodecs; khi không có (HTTP qua IP LAN) thì dùng MSE (`mse-player.ts`).
- Có thể mở socket video và một socket điều khiển riêng (`/ws?video=0`).
- Ngoài stream, client còn gọi các route như `/api/devices`, `/api/foreground`, `/api/session`, `/api/metrics`, `/api/logcat` (một số chỉ khi bật).

Độ tương thích với hub 0.26.1 và các hành vi còn lại đã kiểm ở P0 (§2.4).

### 2.4 Kết quả P0

Môi trường: Windows 10, Node 24.18.1, Sony A204SO (Android 14, USB), prototype ngoài repo (hub 0.26.1 + hub-client 1.14.1 + proxy chặn mặc định, chỉ nghe loopback). Trang thử chạy trong Chrome trên điện thoại (qua `adb reverse`) ghi lại sự kiện máy thật sự nhận được. Phía máy tính là Chrome/Edge headless do Playwright điều khiển. HTTP không an toàn được mô phỏng bằng tên `http://insecure.test` trỏ về loopback (`isSecureContext=false`, không có `VideoDecoder`); **chưa** thử qua IP LAN thật.

| Kiểm tra | Kết quả |
|---|---|
| WebCodecs (Chrome) | Đạt. Khung đầu 487–2330 ms qua ba lần mở (lần đầu chậm nhất) |
| MSE, HTTP không an toàn (Chrome và Edge) | Đạt. Khung đầu 567 và 589 ms |
| Chạm đến khi pixel trên trình duyệt đổi (15 lần mỗi lượt) | WebCodecs trung vị 67 và 69 ms (53–106). MSE trung vị 126 ms (64–191) |
| **Pipeline cũ**, cùng trang thử | 2,4 fps. Từ gọi tap đến có khung mới: trung vị 548 ms (489–758); riêng lời gọi tap 326 ms. Đo trong tiến trình Python, **chưa gồm** HTTP và vẽ trên trình duyệt |
| Hình chuyển động liên tục | Khoảng 63–64 gói video/s. Số lần hình đổi đếm được trên canvas headless là 28–31/s (phép lấy mẫu có thể là giới hạn). CPU hub 2–3% một lõi, khoảng 43 kB/s với hình thử rất đơn giản; **chưa** đại diện cho tải nặng, chưa đo CPU proxy |
| Tap, vị trí | Toạ độ điện thoại nhận khớp vị trí bấm |
| Kéo | Điện thoại nhận đủ 30 `move` **trước khi** nhả; một `down`, không có tap thừa |
| Giữ lâu 900 ms | Một `down`, một `up` sau 894–912 ms |
| Chuyển sang bận khi đang chạm | Proxy gửi `up`; click sau đó không tới máy; video vẫn stream. Dùng cờ giả lập, **chưa** dùng `DeviceExecutionLock` thật |
| Xoay màn hình | Stream đổi sang 1280×548 sau 322 ms và xoay lại được; chạm vẫn tới đúng |
| Nút Home, Back | Hoạt động |
| Gõ ASCII, ký hiệu, Backspace, Enter | Đạt |
| Gõ chữ tiếng Việt (`đ ư ơ ệ`) và emoji qua hub | **Không đạt:** mọi ký tự ngoài ASCII bị mất |
| Dán từ máy tính | **Không đạt:** client Android báo `clipboard: false`, không gửi gì |
| Lăn chuột | **Không đạt:** client Android không có `sendScroll`, không gửi gì |
| Accessibility Helper `send_text` (1.2.0, đã cài sẵn) | Unicode đúng, 32–41 ms; **luôn nối vào cuối ô**, không theo con trỏ |
| Helper `set_clipboard` + `KEYCODE_PASTE` | Unicode và emoji **đúng vị trí con trỏ**; bước clipboard 39 ms. Phím PASTE gửi bằng `adb shell input`, **chưa** gửi qua WebSocket của hub |
| ADBKeyboard (đường Unicode hiện tại) | Không được cài trên máy này, nên theo mã, text Unicode ở bản hiện tại sẽ báo lỗi |
| Ghi video bằng lệnh `build_scrcpy_record_command` song song Live View | Đạt: Live View qua mọi bước tap/kéo/giữ/bận (trung vị 79 ms); file 20,3 s, 181 khung, `ffmpeg` giải mã không lỗi. Dùng scrcpy 4.1 trên PATH; **chưa** chạy tác vụ Flash/Pro thật |
| Tắt mềm (đóng stdin → preload phát `SIGTERM`) | Đạt 2/2: thoát mã 0 sau khoảng 70 ms, không còn `adb forward` hay tiến trình scrcpy trên máy |
| Tắt cứng | Để lại `adb forward`; tiến trình scrcpy trên máy tự thoát |
| Kết nối mạng của tiến trình hub khi stream | Ảnh chụp một thời điểm: kết nối TCP đều là loopback, không có UDP endpoint. Không bao gồm tiến trình con |
| Next static export | Build được với `next/dynamic`, `ssr: false`. Tổng JS/CSS 1.221.184 → 1.404.760 byte (+183.576), đạt budget 4 MiB; First Load `/remote` 104 kB. Runtime được thử bằng bundle esbuild, **chưa** chạy bản Next export trong trình duyệt |

Client tự gọi nhiều route phụ và đều bị proxy trả 404 mà stream, chạm, gõ ASCII vẫn chạy: `/api/devices`, `/api/foreground`, `/api/metrics`, `/api/camera`, `/api/location`, `/api/network`, `/api/uimode`, `/api/font-scale`, `/api/font-weight`, `/api/display-density`, `/api/reduce-motion`, `/api/high-text-contrast`, `/api/software-keyboard`, `/api/fold`, `/api/stream-mode`, `/api/stream-settings`. Chỉ mở `GET /api` và WebSocket. Hệ quả thấy được là lỗi 404 trong console trình duyệt.

Message đã quan sát: `touch {ack,type,action,x,y,pointerId}`, `key {ack,type,keycode}`, `text {ack,type,text}` (mỗi ký tự một message), `back {ack,type}`. Theo mã còn có `reset-video`. Cổng phải chấp nhận trường `ack`.

## 3. Quyết định thiết kế

### 3.1 Hub là tiến trình con, chỉ nghe loopback

Trình duyệt **không bao giờ** nối thẳng vào hub.

```
Trình duyệt ──(cùng origin)──> FastAPI /api/device-hub/*
                                   │  kiểm quyền, kiểm thiết bị, lọc điều khiển,
                                   │  gắn Authorization: Bearer <token>
                                   ▼
                       expo-device-hub 127.0.0.1:<port ngẫu nhiên>
                                   │ adb forward
                                   ▼
                            scrcpy-server trên điện thoại
```

Lệnh khởi chạy:

```
node [--import <preload>] <hub>/dist/server/cli.mjs
  --host 127.0.0.1 --port <port trống> --require-token
  --platform android --stream-source scrcpy
  --hide-sidebar --hide-boot-device
```

- Đặt `EXPO_DEVICE_HUB_STATE_DIR` vào thư mục runtime của ARTEMIS.
- Đọc token từ dòng khởi động trên stdout; **che token** trước khi ghi log; không trả token cho trình duyệt.
- `--stream-source scrcpy` ép dùng một đường capture cho cả emulator (mặc định của CLI là `grpc-screenshot`). P0 phải xác nhận trên emulator.
- Tham số chất lượng khởi điểm: `--max-dimension 1280`, `--video-fps 60`, `--video-bitrate 8000000`. Chỉnh sau khi đo.
- Windows: dùng preload giống t3code để emulator do hub spawn không mở cửa sổ console và không bị `detached` (`apps/server/src/device/deviceHubNodeArgs.ts` bên repo t3code; MIT, giữ ghi chú bản quyền nếu chép mã).

### 3.2 Vòng đời (`DeviceHubSupervisor`)

- **Khởi động lười:** chỉ spawn khi có yêu cầu đầu tiên. Console không có Node hoặc hub vẫn phải khởi động bình thường.
- Chỉ một instance cho mỗi server; khoá async chống spawn trùng.
- Chờ `/readyz` có timeout; crash thì khởi động lại với backoff, giới hạn số lần.
- **Dừng khi rảnh:** không còn viewer trong N phút (đề xuất 2) thì dừng hub, vì hub có thể tiếp tục capture dù không còn client.
- Không gọi route theo thiết bị (`/api?device=…`, `/health?device=…`) để thăm dò thiết bị không có người xem, vì lời gọi này bật capture.
- **Tắt mềm trên Windows:** mã CLI đăng ký xử lý `SIGINT`/`SIGTERM`, nhưng `terminate()` trên Windows là tắt cứng. Preload nghe stdin đóng rồi gọi `process.emit('SIGTERM','SIGTERM')`; quá timeout mới kill. P0 xác nhận cách này dọn sạch (§2.4).
- Server chết đột ngột: stdin của hub là pipe do server giữ, nên khi server chết pipe đóng và hub tự tắt mềm. Cách này dùng chung cho mọi nền tảng, thay cho Job Object / process group đã dự kiến. Đã kiểm bằng cách tắt cứng server trên Windows.
- Dọn dẹp chỉ tác động tài nguyên của hub mà ARTEMIS sở hữu. **Cấm** `adb forward --remove-all`, kill mọi `scrcpy` hoặc restart ADB server: ứng dụng khác và bộ ghi video của ARTEMIS có thể đang dùng.

### 3.3 Proxy: chặn mặc định

Chỉ cho qua đúng những route cần thiết. Mọi route khác trả 404.

| Route (sau prefix `/api/device-hub`) | Method | Ghi chú |
|---|---|---|
| `/vendor/serve-emu/ws` | WebSocket | Video và điều khiển; lọc theo §3.4 |
| `/vendor/serve-emu/api` | GET | Cấu hình stream của một serial |
| `/vendor/serve-emu/health` | GET | Chẩn đoán khi đang xem |

- P0 xác nhận client chạy được khi mọi route phụ bị chặn (§2.4), gồm cả `/api/devices`. Không thêm route nào ngoài bảng trên.
- Client hỏi 16 route đọc phụ một đợt mỗi lần kết nối và bị 404 đúng như thiết kế. Sau khi người dùng chạy thử, access log được lọc **đúng** các dòng `GET … 404` đó (và dòng `httpx` gọi hub loopback thành công); route lạ, method khác và mã lỗi khác vẫn được ghi. Console trình duyệt vẫn hiện 404.
- Kết nối chỉ xem dùng prefix riêng `/api/device-hub-view/` (cùng ba route), thay cho tham số query đã dự kiến.
- Uvicorn bật `permessage-deflate` mặc định; server đã tắt (`ws_per_message_deflate=False`).
- `device` là bắt buộc, phải khớp một thiết bị trạng thái `device` trong `device_pool`. Không để hub tự chọn thiết bị.
- Query chuyển tiếp theo allowlist (`device`, `frame-meta`, `video`).
- Bỏ `cookie`, `authorization`, `origin` từ trình duyệt; proxy tự gắn Bearer.
- Không mở dashboard hub, không dùng iframe: dashboard sẽ đi vòng qua bộ lọc và lộ các chức năng quản trị thiết bị.
- WebRTC **không mở** ở bản đầu. HTTP LAN dùng MSE. Hub quảng bá STUN của Google trong cấu hình WebRTC, nên khi không dùng WebRTC cần xác nhận không có kết nối ra ngoài.
- Backpressure: queue hai chiều phải có giới hạn. Proxy đọc chậm sẽ làm cơ chế bỏ khung của hub hoạt động; nếu proxy đệm vô hạn thì cơ chế này mất tác dụng và hình trễ dồn. Không bật `permessage-deflate` cho video H.264.

### 3.4 Cổng kiểm soát điều khiển

Vì video và điều khiển đi chung một socket, quyền phải được kiểm **theo từng message**, không chỉ lúc mở kết nối.

1. Mỗi message từ trình duyệt: phải là text JSON, giới hạn kích thước, `type` nằm trong allowlist, từng trường đúng kiểu và miền giá trị. Binary hoặc `type` lạ thì bỏ.
2. `reset-video` luôn được qua (cần cho việc xem).
3. Message điều khiển chỉ được chuyển khi:
   - `server_access_allowed(client_host, bound_host)` đúng (giữ chính sách hiện tại trong mã: ranh giới theo địa chỉ server lắng nghe);
   - thiết bị không có chủ khoá `DeviceExecutionLock`;
   - kết nối không phải **chỉ xem** (tab Live trong Workspace). Kết nối chỉ xem được server ghi nhận bằng tham số riêng của proxy, bị loại khỏi query trước khi chuyển tiếp.
4. `key`: chỉ keycode tương ứng với `REMOTE_KEYCODES` hiện tại, cộng các phím mà `hub-client` thật sự cần (P0 liệt kê).
5. `text`: tối đa 300 byte UTF-8 mỗi gói, tổng độ dài có giới hạn.
6. **Trạng thái bận:** một watcher cho mỗi serial đang có viewer đọc `DeviceExecutionLock.get_active_owners()` mỗi ~250 ms và lưu cache. Không đọc file khoá cho từng `move`.
7. Khi thiết bị chuyển sang bận, hoặc socket trình duyệt đứt trong lúc đang chạm, proxy gửi `up` cho mọi `pointerId` còn giữ để tránh "kẹt ngón tay".
8. UI lấy trạng thái bận từ `/api/remote/state` để khoá điều khiển và hiện banner. Đây chỉ là hiển thị; cổng thật nằm ở server.
9. Khe hở còn lại: tối đa một chu kỳ watcher giữa lúc tác vụ lấy khoá và lúc chặn. Nếu không chấp nhận được, cho đường lấy khoá phát sự kiện nội bộ; nhưng worker chạy ở tiến trình khác nên cần thiết kế riêng.
10. Không log nội dung `text` hay chuỗi phím. Chỉ log serial, loại lệnh, độ dài.
11. Khi triển khai: proxy **dựng lại** message từ các trường đã kiểm (không chuyển nguyên văn), ép `ack: false`, từ chối `tap`/`swipe` và `key` có `action`/`metaState` (client không gửi), và bỏ `move`/`up` của ngón mà `down` đã bị chặn.

### 3.5 Văn bản tiếng Việt / Unicode, dán và cuộn

P0 xác nhận đường `text` của hub **làm mất mọi ký tự ngoài ASCII**. Thiết kế:

- **ASCII:** proxy chuyển thẳng message `text` vào hub.
- **Có ký tự ngoài ASCII:** proxy không chuyển message đó. Server đặt chuỗi vào clipboard qua Accessibility Helper (`set_clipboard`), rồi gửi `{type:"key", keycode:279}` (PASTE) trên chính kết nối tới hub. Giao diện không phải đổi cách gửi từng ký tự.
- **Thứ tự:** mỗi kết nối có một hàng đợi điều khiển. Phải xong bước clipboard và PASTE mới chuyển message tiếp theo. Vì PASTE được máy xử lý bất đồng bộ, P2 phải kiểm chứng gõ nhanh nhiều ký tự có dấu; nếu ký tự bị thay thế hoặc lặp thì cần gom ký tự hoặc chờ xác nhận.
- **Dán từ máy tính:** client không hỗ trợ, nên UI bắt sự kiện `paste` và gửi qua `POST /api/remote/input/text` (giữ endpoint này, đổi sang clipboard + PASTE). Endpoint áp dụng cùng cổng quyền và trạng thái bận như §3.4.
- **Không dùng** `send_text` của helper làm đường chính: nó chỉ nối vào cuối ô. Theo mã Java, nó ghi lại toàn bộ nội dung ô bằng `ACTION_SET_TEXT`.
- **Tác dụng phụ:** clipboard của điện thoại bị ghi đè. Ghi rõ trong tài liệu người dùng; không log nội dung.
- **Phụ thuộc:** helper phải được cài và bật. Chỉ gắn vào helper đang chạy (`provision_on_connect=False`), không tự cài hay nâng cấp từ trang Remote. Không có helper thì trả `unicode_input_unavailable`; ASCII vẫn dùng được.
- Đường ADBKeyboard đã được gỡ khỏi Remote.
- Khi triển khai: các ký tự đang chờ được **gom** thành một lần dán, mỗi thiết bị chỉ có một bước clipboard + PASTE tại một thời điểm, và chờ 120 ms sau PASTE trước lần ghi tiếp theo. Đã kiểm trên máy thật: gõ một câu tiếng Việt ở nhịp 60 ms và 5 ms đều đúng.
- Dán từ máy tính khi không có helper: văn bản ASCII vẫn gõ được qua `adb shell input text`.

**Cuộn chuột:** UI tự đổi sự kiện `wheel` thành cử chỉ kéo bằng `client.sendTouch`, gộp theo khung hình, mỗi lúc chỉ một cử chỉ, tự nhả khi ngừng lăn. Cử chỉ này đi qua cùng cổng điều khiển.

### 3.6 Frontend dùng `@expo/hub-client`

Chọn gói chính thức thay vì tự viết hoặc chép client của t3code: có sẵn giải mã, dự phòng MSE, kết nối lại và ánh xạ chạm. Ghim **chính xác** `1.14.1`. Nếu P0 không đạt, phương án B là viết client tối thiểu theo `packages/client-runtime/src/device/stream.ts` của t3code (nhánh `serve-emu`), kèm tự làm đường dự phòng.

- Component chung `src/features/device-live/DeviceLiveView.tsx`, props: `serial`, `viewOnly`. Bọc `DeviceClientProvider key={serial}`, `platform="android"`, `baseUrl` là `/api/device-hub/vendor/serve-emu` (cùng origin), không truyền token.
- Nạp bằng `next/dynamic` với `ssr: false` để không phá static export và budget bundle (`npm run budget:check`).
- Trạng thái hiển thị theo client: `idle`, `connecting`, `reconnecting`, `streaming`, `error`; giữ khung cuối khi `reconnecting`; có nút thử lại.
- **Phát hiện khi triển khai:** với Android, `DeviceScreen` biến Ctrl+V thành chữ `v` và chặn sự kiện `paste`. Lớp bọc chặn tổ hợp Ctrl/⌘ (trừ AltGr), F5, F11, F12 trước khi component nhận.
- Rời trang hoặc đổi tab thì đóng kết nối. Tab trình duyệt bị ẩn quá một khoảng thì ngắt, quay lại thì nối lại.
- Cuộn chuột và dán: tự cài đặt theo §3.5.
- Giao diện xem theo kiểu T3 Code (thêm sau nghiệm thu): khung máy vẽ bằng CSS và thanh nút dọc cạnh máy (Home, Back, Recents, Power, lưu ảnh khung hình ở độ phân giải của stream, bật/tắt khung, toàn màn hình). Tab Live chỉ có khung, không có thanh nút. Không làm các nút đổi cài đặt trên máy (sáng/tối, cỡ chữ, bảng công cụ, xoay) vì proxy chặn và §1 để ngoài phạm vi; không làm chế độ 3D.
- `/remote/`: giữ combo box, banner thiết bị bận, bật/tắt bắt bàn phím; thêm Back, Home, Recents, Power. Gỡ mã tự tính tap/swipe và `input-mapping.ts` khi không còn dùng.
- `viewOnly` phải được thực thi ở **cả hai phía**: UI không gắn handler, proxy chặn điều khiển.
- Workspace: tab Live dùng `session.device_serial`. Nếu phiên không có serial, hiện trạng thái trống, **không** tự chọn thiết bị khác.

### 3.7 Dự phòng và công tắc

- **Khác plan:** công tắc `ARTEMIS_LIVEVIEW_BACKEND` **không được tạo**. P1–P5 làm liền trong một thay đổi chưa phát hành, nên không có bản trung gian nào cần chuyển qua lại. Rollback là bỏ hoặc revert thay đổi. `/api/device-hub-status` trả cố định `backend: "hub"`.
- P5 **gỡ hẳn** MJPEG và công tắc (đã chốt, §8). Máy không cài được Node hoặc hub sẽ không có Live View; UI hiện lỗi rõ ràng (`node_missing`, `hub_not_installed`), các chức năng khác của console vẫn chạy. Rollback khi đó là revert release.

## 4. Contract API mới

| Endpoint | Mô tả |
|---|---|
| `GET /api/device-hub-status` | `{backend, state: stopped\|starting\|ready\|error\|unavailable, version, error_code, detail}`. Không chứa token hay port nội bộ |
| `/api/device-hub/{allowlist}` | Proxy ở §3.3 |
| `POST /api/remote/input/text` | **Giữ lại** cho dán từ máy tính; đổi sang clipboard + PASTE (§3.5) |
| `GET /api/remote/devices` | Giữ nguyên; `screen_width`/`screen_height` không còn phụ thuộc MJPEG producer (lấy từ client hoặc bỏ) |
| `GET /api/remote/state` | Giữ phần trạng thái và `controllable`/`reason`; bỏ `frame_sequence`, `frame_age_ms`, `stream_url` |

Mã lỗi ổn định: `node_missing`, `hub_not_installed`, `hub_start_failed`, `hub_unavailable`, `device_not_found`, `device_unauthorized`, `device_busy`, `control_disabled`, `unsupported_adb_endpoint`, `unicode_input_unavailable`.

Message bị cổng chặn thì bỏ lặng lẽ và tăng bộ đếm; không đóng socket video. Client biết lý do qua `/api/remote/state`.

## 5. Cấu trúc mã nguồn dự kiến

| File | Việc |
|---|---|
| `apps/device_hub/package.json`, `package-lock.json` (mới) | Ghim `expo-device-hub@0.26.1` và toàn bộ cây phụ thuộc |
| `apps/device_hub/launcher.mjs` (mới) | Tắt mềm, preload Windows |
| `apps/admin_console/services/device_hub_service.py` (mới) | Supervisor |
| `apps/admin_console/services/device_hub_gate.py` (mới) | Validate message, quyền, trạng thái bận, nhả pointer |
| `apps/admin_console/routers/device_hub.py` (mới) | Proxy HTTP/WebSocket, status |
| `apps/admin_console/server.py` | Gắn router; dừng hub trong `on_shutdown` |
| `routers/remote.py`, `routers/stream.py` | Gỡ endpoint cũ ở P5 |
| `services/device_stream_service.py`, `device_input_service.py` | Gỡ hoặc thu gọn ở P5 (còn lại `require_device`, `REMOTE_KEYCODES`, đường text nếu cần) |
| `apps/showcase_next/src/features/device-live/` (mới) | `DeviceLiveView` |
| `features/remote/*`, `workspace/components/workspace-panels.tsx` | Chuyển sang component mới |
| `apps/showcase_next/scripts/serve-acceptance.py` | Stub HTTP và WebSocket của proxy |
| `artemis/core/diagnostics/` | `artemis doctor` kiểm tra Node, hub đã cài, đúng phiên bản (mức tuỳ chọn, không làm hỏng verdict) |
| `install.ps1`, `install.sh`, `start.bat`, `start.sh`, `scripts/start.ps1` | `npm ci` cho `apps/device_hub` |
| `README.md`, `README_VI.md`, `docs/installation.md` | Yêu cầu Node, hành vi mới |
| `pyproject.toml` / đóng gói | Đưa manifest và launcher vào bản phân phối |

Theo `AGENTS.md`: sửa `start.sh`/`start.bat` và `install.sh`/`install.ps1` cùng lúc; sửa hai README cùng lúc; kiểm tra cả sáu file trước khi push.

Cài đặt: dùng `npm ci` theo lockfile, **không** dùng `npx expo-device-hub` lúc chạy. Lỗi cài hub không được chặn ARTEMIS; chỉ Live View báo `hub_not_installed`. Máy không có mạng cần hướng dẫn riêng.

## 6. Các giai đoạn triển khai

Mỗi giai đoạn kết thúc bằng tiêu chí rõ ràng; không đạt thì dừng và xem lại thiết kế.

### P0 — Kiểm chứng khả thi (cổng quyết định)

Chi tiết kết quả ở §2.4.

- [x] hub-client 1.14.1 + hub 0.26.1 xem và điều khiển được máy Sony.
- [ ] Emulator với `--stream-source scrcpy`: **chưa thử**, máy thử không có AVD.
- [x] HTTP không an toàn chạy qua MSE trên Chrome và Edge (mô phỏng trên loopback).
- [ ] Qua IP LAN thật và Safari iOS: người dùng tự thử **sau khi hoàn thành triển khai** (§8).
- [x] Build được trong Next static export; đo phần bundle tăng thêm.
- [x] Liệt kê request/message; client chạy với allowlist.
- [x] Unicode: hub không đạt; đã tìm được đường clipboard + PASTE (§3.5).
- [x] Xoay màn hình.
- [ ] Khoá/mở màn hình, rút và cắm lại USB: **chưa thử**.
- [x] Chạy song song với lệnh ghi video của ARTEMIS.
- [ ] Tác vụ Flash/Pro thật cùng `DeviceExecutionLock` thật: chuyển sang P2.
- [x] Tắt mềm và tắt cứng trên Windows.
- [x] ADB server từ xa (**phân tích mã, chưa chạy thử**): `serve-emu` nối tới `adb forward` bằng địa chỉ cố định `127.0.0.1`, nên forward do ADB server máy khác mở sẽ không tới được. Endpoint không phải local trả `unsupported_adb_endpoint`.
- [x] Binary ADB: `serve-emu` gọi `adb` theo `PATH`. Supervisor phải thêm thư mục của `find_adb()` vào đầu `PATH` (prototype đã làm). Máy thử có hai bản ADB (37.0.1 trong SDK, 37.0.0 cạnh scrcpy); không thấy dấu hiệu ADB server restart trong lúc thử.
- [x] Kết nối ra ngoài: không thấy trong ảnh chụp kết nối của tiến trình hub.

**Kết luận P0:** đủ cơ sở để vào P1 trên Windows với máy thật. Ba việc phải tự làm thêm so với kế hoạch ban đầu: Unicode, dán, cuộn chuột.

### P1 — Đóng gói và supervisor ✅

Manifest ghim phiên bản, `DeviceHubSupervisor`, status endpoint, `artemis doctor`, script cài đặt hai nền tảng.

Tắt mềm theo cách đã kiểm ở P0 (đóng stdin → preload phát `SIGTERM`).

Xong khi: khởi động/dừng/crash/restart có test; thiếu Node thì console vẫn chạy; token không xuất hiện trong log.

### P2 — Proxy và cổng bảo mật ✅

Proxy HTTP/WS và toàn bộ §3.3, §3.4.

Xong khi: test bảo mật ở §7 đạt hết. **Không nối UI trước khi cổng này đạt.**

### P3 — Remote Phone ✅

`DeviceLiveView` và trang `/remote/` mới, sau công tắc `hub`.

Xong khi: tap, kéo, giữ lâu, cuộn, phím, text ASCII và Unicode, dán hoạt động; không còn tap thừa; thiết bị bận thì chỉ xem.

### P4 — Workspace Live ✅

Tab Live dùng `DeviceLiveView viewOnly`. Đổi mặc định sang `hub` sau khi đạt §7 và chạy thử ổn định.

### P5 — Dọn dẹp ✅

Gỡ `/api/remote/stream`, `/api/stream/device-live`, REST input `tap`/`swipe`/`key` (giữ `text`, §3.5), `DeviceStreamService`, mã frontend cũ, công tắc. Trước khi gỡ, tìm lại mọi nơi tham chiếu, gồm `playground/` và client bên ngoài. Cập nhật test: `test_remote_input.py`, `test_lan_api_access.py`, `tests/unit/utils/test_hidden_subprocess.py`, `remote-phone.spec.mjs`, `static-export.spec.mjs`. Cập nhật tài liệu.

## 7. Kiểm thử và nghiệm thu

### Backend (`pytest`, hub giả)

- Supervisor: spawn một lần khi gọi đồng thời, đọc và che token, timeout, crash, dừng khi rảnh, tắt cùng server.
- Proxy: route ngoài allowlist trả 404 (đặc biệt cài app, nhập file, xoá dữ liệu, cấp quyền, logcat, session replay, `/api/tap`); sai method; thiếu hoặc sai serial; header nhạy cảm không bị chuyển tiếp.
- Bảo mật: Origin lạ, Host lạ bị từ chối trên WebSocket; client không loopback khi server bind loopback; message sai kiểu, quá lớn, binary, `type` lạ không tới hub.
- Cổng: thiết bị bận chặn mọi message điều khiển nhưng giữ video; kết nối chỉ xem không điều khiển được kể cả khi tự gửi message; chuyển sang bận giữa lúc kéo hoặc đứt socket thì có `up`.
- Backpressure: viewer chậm không làm bộ nhớ tăng vô hạn và không làm chậm viewer khác.

### Frontend

- Vitest: các trạng thái, đổi thiết bị đóng kết nối cũ, `viewOnly`, thiếu `device_serial`.
- `npm run lint`, `typecheck`, `test`, `build`, `budget:check`.
- Playwright với proxy giả: Remote Phone và tab Live.

### Thiết bị thật

Đo trước (MJPEG) và sau (hub) trên cùng máy, cùng kịch bản. Độ trễ hình đo bằng quay camera tốc độ cao thấy cả điện thoại và màn hình trình duyệt, hoặc đồng hồ mili-giây hiển thị trên điện thoại.

| Chỉ số (USB, cùng máy với trình duyệt) | Mục tiêu đề xuất, chưa phải cam kết |
|---|---|
| Khung đầu tiên khi hub đã chạy (p95) | ≤ 1,5 s |
| Khung đầu tiên khi hub chưa chạy (p95) | ≤ 4 s |
| Từ chạm đến hình đổi (p95) | ≤ 200 ms |
| FPS khi cuộn liên tục | ≥ 30 |
| Chạy 30 phút | Độ trễ không tăng dần; bộ nhớ ổn định |
| Đóng hết viewer | Capture dừng trong thời gian rảnh đã cấu hình; không còn tiến trình hay `adb forward` thừa của hub ARTEMIS |

Kịch bản bắt buộc: hai tab cùng xem một thiết bị; hai thiết bị cùng lúc (nếu có); tác vụ Flash và Pro bắt đầu trong lúc đang kéo; restart server khi đang xem; máy tính ngủ rồi thức; Windows và ít nhất một trong Linux/macOS.

### 7.1 Kết quả nghiệm thu (2026-11-26)

Môi trường: Windows 10, Node 24.18.1, Sony A204SO (Android 14, USB). Server ARTEMIS thật với dữ liệu cô lập, chỉ nghe `127.0.0.1`; UI là bản Next export; phía máy tính là Chrome/Edge headless. Độ trễ đo từ `pointerdown` đến khi pixel giải mã trên trình duyệt đổi, **không** phải đo bằng camera.

| Chỉ số / kịch bản | Kết quả |
|---|---|
| Khung đầu, hub đang chạy (10 lần) | trung vị 1435 ms, p95 1458 ms (mục tiêu ≤ 1500, sát ngưỡng) |
| Khung đầu, hub chưa chạy (6 lần) | 2610–2815 ms (mục tiêu ≤ 4000) |
| Chạm đến hình đổi, WebCodecs (40 lần) | trung vị 61 ms, p95 73 ms |
| Chạm đến hình đổi, MSE, HTTP không an toàn | Chrome p95 194 ms, Edge p95 197 ms (mục tiêu ≤ 200, sát ngưỡng); mô phỏng bằng tên trỏ về loopback |
| Hình chuyển động | 68 gói video/s, khoảng 44 kB/s với hình thử đơn giản; CPU server 7,6% và hub 2,9% một lõi |
| Chạy 30 phút | **Chưa hoàn tất**: dừng ở phút 6,6 để trả lại điện thoại. Phần đã chạy: độ trễ trung vị 75 ms (một phần ba đầu) và 93 ms (một phần ba cuối), tối đa 101 ms; bộ nhớ hub 102 MB, server khoảng 220 MB, heap trình duyệt 7–9 MB. Hai mẫu cuối không ghi nhận pixel đổi, chưa rõ nguyên nhân (có thể do máy được dùng song song). **Chưa đủ để kết luận** độ trễ không tăng dần |
| Đóng hết viewer | Hub dừng sau 127 s; không còn tiến trình scrcpy hay `adb forward` của hub |
| Hai tab cùng xem một thiết bị | Đạt |
| Tap, kéo (30 `move` trước khi nhả), giữ lâu, cuộn, Back/Home, không tap thừa | Đạt |
| ASCII, tiếng Việt, sửa kiểu bộ gõ, Enter, dán Ctrl+V có emoji đúng con trỏ | Đạt |
| `DeviceExecutionLock` thật lấy khoá khi đang kéo | Nhả ngón sau khoảng 60–120 ms, chặn mọi thao tác, video vẫn chạy; mở khoá thì điều khiển lại |
| Tab Live (route chỉ xem) | Đúng thiết bị của phiên; không có nút; trình duyệt không gửi message nào; đóng kết nối khi rời trang |
| Tắt cứng rồi bật lại server khi đang xem | Hub tự thoát và gỡ forward; trang nối lại sau khoảng 7 s, tap hoạt động |
| Tắt/bật màn hình, mở khoá vuốt (máy không đặt PIN) | Stream không đứt; mở khoá qua viewer được |

Kiểm tra tự động: `pytest` 2634 đạt, 19 lỗi còn lại đều **đã có từ trước** khi sửa; Vitest 211 đạt; `eslint` sạch; `tsc` còn 6 lỗi đã có từ trước trong `device-viewer-mode.test.tsx`; build và budget đạt (khoảng 1,43 MB); Playwright 34 đạt, `workspace-follow` lỗi cả trên bản gốc, test `/admin` chỉ đạt khi môi trường build gương có file admin. Wheel chứa manifest và launcher, không chứa `node_modules`.

**Chưa kiểm:** chạy đủ 30 phút; emulator; hai thiết bị cùng lúc; rút và cắm lại USB; máy tính ngủ rồi thức; tác vụ Flash/Pro thật (mới kiểm bằng khoá thiết bị thật); Linux và macOS (gồm `start.sh`/`install.sh` chạy thật; mới kiểm cú pháp và chạy riêng đoạn cài hub bằng Git Bash); chạy trọn `install.ps1`/`install.sh`; IP LAN thật; Safari iOS.

### 7.2 Lỗi sau nghiệm thu: hình đứng qua HTTP LAN (27/11/2026)

**Hiện tượng:** mở trang qua `http://<IP LAN>`, sau khoảng 30 giây hình đứng yên; thiết bị vẫn nhận thao tác. Người dùng gặp khi bấm Home/Back trên LDPlayer. Các lần đo MSE trước đó ngắn hơn 30 giây nên không phát hiện.

**Nguyên nhân:** bộ phát MSE của `@expo/hub-client` 1.14.1 xoá phần đệm cũ hơn 30 giây bằng `SourceBuffer.remove`. Xoá một keyframe thì mọi khung phụ thuộc cũng bị xoá. Luồng scrcpy ở đây chỉ gửi keyframe lúc viewer kết nối, nên cả vùng đệm bị xoá và các khung sau đều bị bỏ (`buffered` rỗng, số khung giải mã đứng yên trong khi gói vẫn đến). Đường WebCodecs không bị.

**Sửa:** `features/device-live/mse-keyframe-fix.ts` thay `pruneBackBuffer`: chỉ xoá đến ngay trước một keyframe mới hơn; chưa có thì gửi `reset-video` để xin. `MsePlayer` không được package export nên dùng alias `hub-client-mse-player` (`next.config.ts`, `vitest.config.ts`). `tests/mse-keyframe-fix.test.ts` chạy trên prototype thật; nâng `@expo/hub-client` thì phải kiểm lại và bỏ bản vá nếu upstream đã sửa.

**Đã kiểm:** Chrome headless qua IP LAN thật, LDPlayer (`emulator-5554`), 140 giây: 38/38 lần đổi màn hình hình theo kịp, đệm được cắt ở khoảng 30, 61, 91 giây. `localhost` (WebCodecs) 12/12. Chưa thử Safari iOS và phiên dài hơn.

## 8. Rủi ro và quyết định mở

| Rủi ro | Giảm thiểu |
|---|---|
| Hub và hub-client đổi API (mới, phiên bản 0.x của hub) | Ghim chính xác; nâng cấp chỉ khi chạy lại checklist P0 |
| Hub là công cụ quản trị thiết bị đầy đủ | Loopback + token + proxy chặn mặc định + lọc từng message |
| Tiến trình local khác nối vào hub | Port loopback ngẫu nhiên và token; state dir giới hạn quyền đọc |
| Tăng phụ thuộc: Node lúc **chạy**, module native, ~79 MB | Khởi động lười, báo lỗi rõ, `doctor` kiểm tra; thử cài trên cả ba hệ điều hành |
| Máy yếu hoặc encoder phần cứng không đủ cho hai phiên scrcpy | P0 thử song song với recorder; hạ `max-dimension`, FPS, bitrate |
| Video đi qua Python tốn CPU | Chuyển tiếp nguyên gói, không giải mã; đo CPU. 8 Mbps khoảng 1 MB/s mỗi viewer ở tải đỉnh |
| Nhiều viewer qua LAN chậm | Giới hạn số viewer, dựa vào bỏ khung của hub |
| Hub bị tắt cứng để lại `adb forward` | Tắt mềm (§3.2); chỉ dọn mục chứng minh được là của mình |

### Quyết định đã chốt

1. **MJPEG:** gỡ hẳn ở P5, chỉ còn một pipeline. Chấp nhận: máy không cài được hub sẽ không có Live View. MJPEG chỉ tồn tại trong giai đoạn chuyển tiếp P1–P4.
2. **Điều khiển qua LAN:** giữ chính sách hiện tại trong mã. Server bind ngoài loopback thì mọi client vào được console đều điều khiển được điện thoại; không thêm cờ bật riêng trong đợt này. Cổng ở §3.4 (thiết bị bận, chỉ xem, lọc message) và kiểm tra Host/Origin vẫn áp dụng.

### Quyết định còn mở

3. **Hỗ trợ Safari/iOS khi mở qua HTTP LAN:** người dùng tự thử sau khi hoàn thành triển khai rồi quyết định. Không chặn P0–P5. Lưu ý: P5 gỡ MJPEG, nên nếu muốn thử Safari khi vẫn còn đường lui thì thử ở cuối P4.

## 9. Rollout và rollback

- Không có công tắc chuyển tiếp (§3.7); rollback là bỏ hoặc revert thay đổi.
- Không đổi schema database hay định dạng replay.
- Nâng cấp bản cài cũ: script cập nhật chạy `npm ci` cho `apps/device_hub`; build lại frontend.
- Sau P5: rollback bằng revert release.
- Plan dự kiến mỗi giai đoạn một PR. Thực tế các giai đoạn đang nằm chung trong working tree, chưa commit.
