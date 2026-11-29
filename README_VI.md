# Android Automation Studio

Android Automation Studio sử dụng AI để tự động hóa tác vụ trên điện thoại Android và trình giả lập. Mô tả việc bạn muốn làm bằng ngôn ngữ tự nhiên, rồi theo dõi quá trình thực hiện qua giao diện web. Lên lịch tác vụ định kỳ và xem lại kết quả qua nhật ký cùng bản ghi màn hình.

[English](README.md) · **Tiếng Việt**

![Trang chủ với ô nhập tác vụ và các gợi ý](docs/assets/screenshots/home.png)

---

## 🧭 Các tab

Thanh trên cùng có mỗi trang một tab. Điện thoại chỉ hiện icon; máy tính bảng và máy tính hiện cả icon lẫn tên. Nội dung riêng tư và màn hình điện thoại trong ảnh chụp đã được làm mờ.

| Tab | Đường dẫn | Dùng để làm gì |
| --- | --- | --- |
| **Home** | `/` | Mô tả tác vụ rồi chạy bằng Flash hoặc Pro. |
| **Workspace** | `/workspace/` | Theo dõi tác vụ: log, kế hoạch, ghi chú, mức sử dụng, lịch sử và xem lại. |
| **Remote** | `/remote/` | Xem và điều khiển một thiết bị Android. [Chi tiết](#remote-phone-và-live-view) |
| **Farm** | `/phone-farm/` | Chạy một prompt kiểm thử trên nhiều thiết bị. [Chi tiết](#farm-phone-farm) |
| **Tester** | `/test-plan/` | Lưu test case và chạy chúng trên điện thoại. [Chi tiết](#tester-test-plan) |
| **Schedule** | `/task-schedule/` | Chạy tác vụ đã lưu theo lịch định kỳ. |
| **Settings** | `/settings/` | Mô hình, khóa API, thiết bị, ngôn ngữ và giao diện sáng/tối. |

### Workspace

![Không gian làm việc ba cột với nội dung phiên cá nhân đã được làm mờ](docs/assets/screenshots/workspace.png)

### Remote

![Tab Remote với màn hình máy ảo trong khung điện thoại, thanh nút điều khiển và trạng thái thiết bị; nội dung màn hình đã được làm mờ](docs/assets/screenshots/remote.png)

### Farm

![Tab Farm với ô prompt, thanh công cụ có phân trang và bốn máy ảo kèm trạng thái chạy; prompt và nội dung màn hình đã được làm mờ](docs/assets/screenshots/farm.png)

### Tester

![Test suite trên tab Tester với tuỳ chọn chạy, tiến độ và bảng test case; tên dự án, package và nội dung case đã được làm mờ](docs/assets/screenshots/tester.png)

### Schedule

![Lịch tác vụ với tên, hướng dẫn và người nhận cá nhân đã được làm mờ](docs/assets/screenshots/task-schedule.png)

---

## ⚡ Bắt đầu nhanh

Chạy lệnh phù hợp với hệ điều hành của bạn:

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/jokerhung/android-automation-studio/main/install.ps1 | iex
```

**Linux / macOS (Bash):**

```bash
curl -fsSL https://raw.githubusercontent.com/jokerhung/android-automation-studio/main/install.sh | bash
```

Sau đó mở **[http://localhost:8009/](http://localhost:8009/)** hoặc URL mà trình cài đặt hiển thị.

Xem [chi tiết cài đặt và tình trạng phát hành](docs/installation.md).

---

## ✨ 10 tính năng nổi bật

- 🤖 **Tự động hóa Android bằng ngôn ngữ tự nhiên** — mô tả mục tiêu và thực hiện trên điện thoại hoặc trình giả lập đã được cấp quyền.
- ⚡ **Chế độ Flash và Pro** — thực hiện trực tiếp các tác vụ đơn giản, hoặc lập kế hoạch và kiểm chứng cho quy trình phức tạp.
- 🖥️ **Theo dõi thực thi trực tiếp** — xem các thẻ hành động, nhật ký, kế hoạch, ghi chú, mức sử dụng và lịch sử tác vụ trong cùng một giao diện.
- 🎬 **Ghi hình và phát lại** — xem lại hình ảnh thiết bị, các bước đã ghi và video với thanh thời gian cùng tùy chỉnh tốc độ.
- 📅 **Lịch tác vụ định kỳ** — chạy theo khoảng thời gian, hằng ngày hoặc hằng tuần, với lựa chọn múi giờ, xem trước và lịch sử.
- 🧠 **Tùy chỉnh nhà cung cấp AI** — chọn mô hình mặc định/dự phòng, khóa API hoặc cầu nối OpenAI ACP cục bộ.
- 📱 **Công cụ thiết bị Android** — ADB cục bộ/từ xa, điều khiển trình giả lập và trang Remote Phone với màn hình H.264 thời gian thực cùng điều khiển cảm ứng.
- 🧩 **Phone farm** — chạy một prompt kiểm thử trên nhiều thiết bị từ tab **Farm** và so sánh màn hình, kết quả của từng máy.
- 🧪 **Quản lý test case** — tổ chức dự án, suite và case trong tab **Tester**, chạy chúng trên điện thoại, nhập hoặc xuất Excel.
- 🔌 **Tích hợp MCP** — cung cấp khả năng tự động hóa cho các trợ lý AI tương thích thông qua máy chủ MCP kế thừa từ ARTEMIS.

---

## 🛡️ Kiến trúc bảo mật

```mermaid
flowchart LR
    Browser["Trình duyệt: giao diện Next.js tĩnh"] -->|"HTTP cục bộ hoặc LAN"| API["Backend FastAPI"]
    MCP["Trợ lý AI tương thích / MCP"] --> Runtime["Bộ thực thi tự động hóa ARTEMIS"]
    API --> Runtime
    API --> Config["Cấu hình và thông tin xác thực cục bộ"]
    Runtime -->|"Nội dung tác vụ và quan sát thiết bị"| AI["Nhà cung cấp AI đã cấu hình / cầu nối ACP cục bộ"]
    Runtime -->|"ADB đã được cấp quyền"| Android["Điện thoại Android hoặc trình giả lập"]
```

---

## 📂 Cấu trúc dự án (Monorepo)

| Đường dẫn | Chức năng |
| --- | --- |
| `artemis/` | Bộ thực thi tự động hóa Python, các agent, trình điều khiển thiết bị, dịch vụ và CLI |
| `apps/admin_console/` | Máy chủ web/API FastAPI và các tuyến quản trị |
| `apps/showcase_next/` | Giao diện web Next.js / TypeScript với shadcn/ui; bản xuất tĩnh trong `out/` |
| `apps/device_hub/` | Runtime `expo-device-hub` ghim phiên bản, phục vụ Live View và Remote Phone |
| `packages/artemis-client/` | SDK Python cho client, được quản lý dưới dạng gói trong uv workspace |
| `mcp_server/` | Tích hợp máy chủ MCP cho các trợ lý AI tương thích |
| `scripts/` | Script khởi tạo, build, quản lý vòng đời và kiểm tra |
| `config/` | Tài nguyên cấu hình |
| `docs/` | Hướng dẫn cài đặt, ghi chú triển khai và ảnh chụp màn hình |
| `tests/` | Kiểm tra tự động cho backend và các tích hợp |
| `playground/` | Thử nghiệm container và backend |

### Thiết lập môi trường phát triển

#### Yêu cầu

- Git.
- Python **3.12+**, quản lý bằng [uv](https://docs.astral.sh/uv/).
- Node.js **20.9+** và npm, để build frontend và để chạy Live View / Remote Phone; CI của repository sử dụng Node **22.22.3**.
- Điện thoại Android đã **bật USB debugging và cấp quyền kết nối**, hoặc trình giả lập Android đang chạy.
- ADB để kết nối thiết bị; scrcpy/FFmpeg cho các chức năng liên quan đến ghi hình.
- Thông tin xác thực của nhà cung cấp AI bạn muốn sử dụng.
- Kết nối Internet để cài đặt dependency lần đầu và gửi yêu cầu đến AI trên đám mây.

Các script khởi động tìm hoặc thử cài công cụ còn thiếu, tạo `.env` nếu chưa có, đồng bộ dependency Python và build frontend khi cần. Việc cài đặt có thể cần cấp quyền hoặc không thành công trong môi trường chưa hỗ trợ. Đọc các lời nhắc, bao gồm bước cài đặt IDE/MCP tùy chọn.

#### Windows — PowerShell

**Chạy nhanh:**

```powershell
git clone https://github.com/jokerhung/android-automation-studio.git
cd android-automation-studio
.\start.bat
```

**Build và chạy thủ công** — sau khi cài đủ công cụ cần thiết:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uv sync --locked
npm.cmd ci --prefix apps/showcase_next
npm.cmd run build --prefix apps/showcase_next
npm.cmd ci --prefix apps/device_hub
node apps/device_hub/prepare.mjs
uv run python -m artemis ui --port 8009 --open
```

Để dùng cổng khác hoặc không tự mở trình duyệt:

```powershell
.\start.bat -Port 8010 -NoOpen
```

**Chạy nền hoặc dừng máy chủ** — `start.bat` chuyển tiếp tham số đến `scripts/start.ps1`. Script này cũng có thể khởi chạy máy chủ tách khỏi cửa sổ dòng lệnh (qua `artemis restart --daemon`) và dừng daemon trên một cổng sau khi xác minh danh tính:

```powershell
.\start.bat -Daemon      # build nếu đã cũ, sau đó chạy nền
.\start.bat -Stop        # dừng máy chủ đang chạy, không build
```

**Build lại frontend và khởi động lại** — `scripts/rebuild.ps1` luôn build lại giao diện Next.js Showcase (khác với `start.bat`, chỉ build lại khi mã nguồn thay đổi), rồi khởi động lại máy chủ API và giao diện dùng chung:

```powershell
.\scripts\rebuild.ps1            # build lại và chạy trong cửa sổ hiện tại
.\scripts\rebuild.ps1 -Daemon    # build lại và chạy nền
.\scripts\rebuild.ps1 -Stop      # dừng máy chủ, không build lại
.\scripts\rebuild.ps1 -Port 8010 -NoOpen
```

Cả hai script dừng và khởi động máy chủ bằng các lệnh quản lý vòng đời có xác minh danh tính của Artemis (`artemis ui --restart`, `artemis restart --daemon`, `artemis stop`), không dừng trực tiếp một PID chỉ vì tiến trình đó đang giữ cổng.

#### macOS

Cài đủ công cụ cần thiết, kết nối thiết bị đã cấp quyền, rồi chạy:

```bash
git clone https://github.com/jokerhung/android-automation-studio.git
cd android-automation-studio
bash start.sh
```

Để build và chạy thủ công:

```bash
[ -f .env ] || cp .env.example .env
uv sync --locked
npm ci --prefix apps/showcase_next
npm run build --prefix apps/showcase_next
npm ci --prefix apps/device_hub
node apps/device_hub/prepare.mjs
uv run python -m artemis ui --port 8009 --open
```

Quá trình thiết lập trên macOS có thể dùng Homebrew nếu có. Các tính năng khởi động khi đăng nhập Windows và khay hệ thống Windows không áp dụng cho macOS.

#### Linux

Cài đủ công cụ cần thiết, bảo đảm tài khoản của bạn có quyền truy cập thiết bị Android qua USB, rồi chạy:

```bash
git clone https://github.com/jokerhung/android-automation-studio.git
cd android-automation-studio
bash start.sh
```

Để build và chạy thủ công:

```bash
[ -f .env ] || cp .env.example .env
uv sync --locked
npm ci --prefix apps/showcase_next
npm run build --prefix apps/showcase_next
npm ci --prefix apps/device_hub
node apps/device_hub/prepare.mjs
uv run python -m artemis ui --port 8009 --open
```

Thiết lập trên Linux có thể dùng trình quản lý gói sẵn có hoặc phương án cài trong phạm vi người dùng được hỗ trợ. Quyền USB/cấu hình udev có thể cần thiết lập thủ công. Để chạy không mở trình duyệt hoặc dùng cổng khác:

```bash
bash start.sh --port 8010 --no-open
```

#### Remote Phone và Live View

`/remote/` (tab **Remote**) hiển thị và điều khiển một thiết bị Android; tab **Live** trong Workspace chỉ cho xem và bám theo thiết bị của phiên đang chọn. Hình là H.264 từ scrcpy qua [`expo-device-hub`](https://github.com/expo/expo-device-hub) (MIT). ARTEMIS chỉ khởi chạy hub khi cần, hub chỉ nghe trên loopback và được truy cập qua một proxy có lọc.

- **Yêu cầu:** Node.js 20.9+ lúc chạy và các gói đã ghim trong `apps/device_hub`. Script khởi động và trình cài đặt chạy `npm ci` tại đó, rồi `node prepare.mjs` để tải `scrcpy-server` 4.0 và kiểm tra SHA-256 đã công bố. `uv run artemis doctor` cho biết trạng thái. Thiếu các thành phần này thì chỉ màn hình trực tiếp không dùng được.
- **Điều khiển:** nhấn, nhấn giữ, kéo, lăn chuột, và bàn phím vật lý sau khi bật chế độ bắt phím. Thanh nút cạnh khung điện thoại gồm Back, Home, Recents, Power, lưu ảnh màn hình (khung hình hiện tại, ở độ phân giải của luồng hình), bật/tắt khung điện thoại và toàn màn hình. Khi một tác vụ đang giữ thiết bị, trang chỉ cho xem.
- **Tiếng Việt và ký tự ngoài ASCII, cùng thao tác dán Ctrl/⌘+V:** cần cài và bật ARTEMIS Accessibility Helper trên điện thoại (Remote Phone không tự cài). Văn bản được dán qua clipboard của điện thoại và **ghi đè nội dung đang có**. Gõ ASCII thường không cần helper. Khi thiếu helper, trang không hiện thông báo: ký tự ngoài ASCII gõ vào bị bỏ qua, còn văn bản dán có chứa chúng sẽ không được dán.
- **Quyền truy cập:** quyền điều khiển theo địa chỉ mà server lắng nghe. Nếu server nghe ngoài loopback (mặc định của trình cài đặt), mọi người mở được console đều điều khiển được điện thoại; hãy dùng `--local-only` hoặc mạng tin cậy.
- **ADB:** ADB server phải chạy cùng máy với ARTEMIS; màn hình trực tiếp không hỗ trợ ADB server từ xa.
- Khi mở qua HTTP thường bằng địa chỉ LAN, trình duyệt chuyển từ WebCodecs sang Media Source Extensions, độ trễ cao hơn một chút. Chưa thử trên Safari iOS.

#### Farm (Phone Farm)

`/phone-farm/` (tab **Farm**) chạy một prompt kiểm thử trên nhiều thiết bị Android nối qua ADB. Tính năng dành cho kiểm thử phần mềm, không phải để tạo tương tác tự động trên mạng xã hội.

- **Lưới:** thiết bị chia theo trang, mặc định 6 máy mỗi trang (1, 2, 4, 6, 8 hoặc 10, trình duyệt ghi nhớ). Trên màn hình rộng từ 900 px, tối đa 4 máy nằm trên một hàng, còn 6, 8 hoặc 10 máy chia thành hai hàng. Chỉ trang đang xem mới phát hình, ở chế độ chỉ xem. Có thể ẩn màn hình; tác vụ vẫn chạy. Mọi người xem của server dùng chung giới hạn 12 màn hình trực tiếp.
- **Chạy:** chọn thiết bị (lựa chọn giữ nguyên khi chuyển trang), nhập prompt, chọn Flash hoặc Pro và số máy chạy **cùng lúc** (mặc định 2, tối đa 20), bấm **Chạy tác vụ** (**Run task**) rồi xác nhận. Mỗi máy được chọn chạy prompt một lần; máy đang chờ không giữ chỗ gì cho đến lượt. Mỗi lúc chỉ có một đợt, tối đa 50 máy.
- **Video:** chạy qua farm **không lưu video màn hình**, trừ khi bạn tick **Lưu video** (lựa chọn này không được ghi nhớ giữa các lần mở trang). Khi không lưu, công cụ phân tích video cũng tắt và phần xem lại không có video; muốn lưu thì server cần scrcpy và ffmpeg. Tác vụ chạy từ nơi khác giữ cấu hình video của server.
- **Kết quả:** trạng thái chạy và kết quả kiểm thử tách riêng. **Xong** chỉ có nghĩa tác vụ chạy hết. **Đạt** yêu cầu Pro với mọi mục kiểm tra đều đạt; **Không đạt** là có mục kiểm tra sai hoặc chạy lỗi; mọi trường hợp còn lại, gồm mọi tác vụ Flash đã xong, là **Chưa kiểm chứng** vì kết quả do tác nhân tự báo. Hãy nêu trong prompt khi nào bài test đạt.
- **Dừng:** khi đợt đang chạy, nút **Chạy tác vụ** đổi thành **Dừng đợt**, và đổi lại khi đợt kết thúc. **Dừng đợt** chỉ dừng tác vụ của đợt; "stop all" trong Workspace cũng kết thúc đợt. Sau khi server khởi động lại, máy chưa xong hiện **Bị gián đoạn** và không được chạy lại.
- **Chi phí và quyền truy cập:** chi phí gọi mô hình tăng theo số máy, và prompt tác động lên mọi máy đã chọn, nên hãy dùng máy và tài khoản test. Ai mở được console đều tạo được đợt chạy; xem mục **Quyền truy cập** ở trên.
- **Thiết bị qua mạng** thêm bằng `adb connect` bị quên khi ADB server khởi động lại; cần kết nối lại.

#### Tester (Test Plan)

`/test-plan/` (tab **Tester**) lưu test case và chạy chúng trên điện thoại. Trang **List Project** hiển thị project dạng card; mỗi project có các test suite, mỗi suite có các test case gồm **ID, Step, Expected, Result và Reason**. Đường dẫn ở đầu trang project hoặc suite dùng để quay lại.

- **Chạy:** chọn suite, điện thoại và **Flash** hoặc **Pro**, bấm **RUN** rồi xác nhận. Các case chạy lần lượt, mỗi case là một tác vụ và một phiên riêng; case sau chỉ bắt đầu khi case trước đã kết thúc và được chấm. Đóng trang không làm dừng lượt chạy. Các suite trên **những điện thoại khác nhau** chạy song song; mỗi điện thoại và mỗi suite chỉ có một lượt chạy tại một thời điểm. Case chạy quá 10 phút sẽ bị dừng. Nếu điện thoại mất kết nối liên tục 30 giây khi đang chạy một case, case đó bị dừng và ghi **Lỗi**, phần còn lại của lượt chạy bị huỷ.
- **Ứng dụng được kiểm thử:** không chỉ định, một **package** đã cài, hoặc một file **APK** tải lên (chỉ `.apk`, tối đa 500 MB; chưa hỗ trợ `.aab`, `.apks`, `.xapk` và split APK). APK được cài một lần mỗi lượt bằng `adb install -r`. ARTEMIS không bao giờ tự gỡ hay hạ phiên bản, vì cả hai có thể làm mất dữ liệu ứng dụng; khi gặp xung đột này, lượt chạy báo lỗi và không chạy case nào. Ô **Cấp sẵn quyền khi cài** mặc định tắt. File tải lên bị xoá sau một ngày kể từ lần dùng cuối.
- **Giữa các case:** **Để nguyên** thì chạy tiếp từ màn hình trước đó. **Tắt hẳn ứng dụng** chạy `am force-stop` trước mỗi case, kể cả case đầu; không xoá dữ liệu.
- **Kết quả:** **OK**, **NG** (ứng dụng không làm đúng như mong đợi), **Chưa xác định** (case đã chạy nhưng không đủ căn cứ) hoặc **Lỗi** (không chạy được: mất kết nối hoặc máy bị khoá, lỗi mô hình, quá thời gian, cài đặt lỗi). Thiếu dữ liệu hoặc dữ liệu mâu thuẫn thì không bao giờ là OK. Với **Flash**, mô hình tự chấm lượt chạy của mình, nên hãy hiểu OK là tự đánh giá. Với **Pro**, kết quả lấy từ checker. Mô hình có thể chấm sai: mở phiên từ từng case để xem bằng chứng. Hãy ghi rõ điểm bắt đầu trong **Step**, và viết **Expected** là điều nhìn thấy được trên màn hình.
- **Lịch sử:** mỗi lượt chạy giữ bản sao riêng của các case cùng kết quả. **Lượt mới nhất** gắn kết quả mới nhất vào các case hiện tại; case đã sửa sau đó không hiện kết quả cũ. **Lịch sử** mở một lượt trước đó đúng như lúc chạy. Xoá suite hoặc project cũng xoá các lượt chạy của nó.
- **Excel:** nhập và xuất dùng chung một mẫu `.xlsx` có sheet `TestCases` (`ID`, `Step`, `Expected`, `Result`, `Reason`, `Status`); tải file mẫu trống trên trang suite. Khi nhập chỉ đọc `ID`, `Step` và `Expected`, có xem trước thay đổi, chọn **Gộp** hoặc **Thay toàn bộ**, và không nhập gì nếu có một dòng lỗi (tối đa 500 case mỗi suite, 5 MB). File xuất ra có thể sửa rồi nhập lại; cũng xuất được một lượt chạy cũ đúng như lúc chạy.
- **Video** không được lưu, trừ khi tick **Lưu video**.
- **Quyền truy cập, riêng tư và chi phí:** quyền truy cập giống **Remote Phone**. Khi server lắng nghe ngoài loopback, ai mở được console đều chạy được suite và **cài được APK lên điện thoại của bạn**; đặt `ARTEMIS_TEST_PLAN_APK_UPLOAD=0` để tắt tải lên, và chỉ dùng trong mạng tin cậy. Step và Expected được gửi tới mô hình, lưu trong log và ghi vào file xuất, nên hãy dùng tài khoản kiểm thử. Mỗi case tốn một lần chạy tác nhân.

#### Mở ứng dụng và cấu hình

Các script khởi động mặc định dùng **[http://localhost:8009/](http://localhost:8009/)**. Các lệnh CLI quản lý vòng đời chạy trực tiếp có thể dùng giá trị mặc định khác, vì vậy hãy chỉ định rõ `--port 8009`.

1. Mở **Settings → Models** và thiết lập nhà cung cấp, mô hình mặc định/dự phòng, khóa API và URL tùy chỉnh nếu cần. Làm theo bước xác nhận trước khi lưu/khởi động lại dịch vụ.
2. Mở **Settings → Android** và kiểm tra kết nối thiết bị.
3. Kiểm tra các yêu cầu trong **System & Environment**.
4. Quay lại **Home**, nhập tác vụ và chọn **Flash** hoặc **Pro**.

Không ghi đè `.env` hiện có khi nâng cấp. Không commit thông tin xác thực hoặc đưa mật khẩu thật vào ảnh chụp màn hình hay issue công khai.

Mật khẩu SMTP được mã hóa bằng AES-256-GCM trong SQLite, với khóa riêng tại `%APPDATA%\Artemis\secrets\smtp-aes-gcm.key` (Windows), `~/Library/Application Support/Artemis/secrets/smtp-aes-gcm.key` (macOS), hoặc `${XDG_CONFIG_HOME:-~/.config}/Artemis/secrets/smtp-aes-gcm.key` (Linux). Hãy sao lưu an toàn cả database và khóa. Mật khẩu được lưu mới không phụ thuộc mật khẩu đăng nhập Windows. Nếu mật khẩu DPAPI cũ không đọc được, form Email vẫn hiển thị cấu hình để bạn nhập và lưu mật khẩu thay thế.

Frontend production là **bản xuất tĩnh** trong `apps/showcase_next/out`, được FastAPI phục vụ cùng nguồn với API. Không cần máy chủ Next.js/Node riêng. Sau khi thay đổi frontend, build lại rồi tải lại trình duyệt và bỏ qua bộ nhớ đệm.

#### Đóng gói và chạy kiểm tra

Từ thư mục gốc của repository, sau khi build frontend:

```bash
uv build --package artemis-client --wheel
uv build --package artemis --wheel --sdist
```

Các gói được ghi vào `dist/`. Gói ARTEMIS bao gồm frontend đã build; đây là các bản phân phối Python, không phải bộ cài ứng dụng desktop gốc.

```bash
npm run lint --prefix apps/showcase_next
npm run typecheck --prefix apps/showcase_next
npm test --prefix apps/showcase_next
npm run budget:check --prefix apps/showcase_next
```

Xem [ghi chú triển khai chỉ dùng Next.js](docs/nextjs-only-cutover.md) để biết chi tiết đóng gói. Các lệnh mô tả quy trình cho từng nền tảng; không có nghĩa là mọi tổ hợp hệ điều hành/thiết bị đã được kiểm chứng.

---

## 📄 Giấy phép

[Apache License 2.0](LICENSE). Được sử dụng, sửa đổi và phân phối tự do, bao gồm mục đích thương mại, theo các điều khoản của giấy phép.

Android Automation Studio là bản tùy chỉnh được duy trì độc lập, **clone từ [dự án ARTEMIS của Google](https://github.com/google/artemis)**. Mã nguồn và kiến trúc ARTEMIS ban đầu thuộc công sức của Google cùng các tác giả đóng góp ở dự án gốc. Repository này không phải bản phát hành chính thức của Google và không tuyên bố được Google bảo trợ.

- **Repository này:** [jokerhung/android-automation-studio](https://github.com/jokerhung/android-automation-studio)
- **Dự án gốc:** [google/artemis](https://github.com/google/artemis)
- **Giấy phép:** [Apache 2.0](LICENSE), giữ nguyên các thông báo từ dự án gốc. Mã nguồn kế thừa cũng bao gồm đóng góp từ [Minitap, Inc.](https://github.com/minitap-ai/mobile-use); các thành phần bên thứ ba giữ giấy phép riêng.
