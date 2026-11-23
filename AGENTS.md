# Quy tắc làm việc với repository

## Đồng bộ README song ngữ

- Khi cập nhật `README.md`, phải cập nhật `README_VI.md` tương ứng bằng tiếng Việt trong cùng lần thay đổi.
- Khi cập nhật `README_VI.md`, phải cập nhật `README.md` tương ứng bằng tiếng Anh trong cùng lần thay đổi.
- Giữ hai bản thống nhất về nội dung, bố cục, hướng dẫn, lệnh, liên kết và ảnh minh họa; chỉ khác ngôn ngữ trình bày. Giữ nguyên các lệnh kỹ thuật và đường dẫn, có thể dịch chú thích trong lệnh.
- Trước khi hoàn tất, kiểm tra cả hai file để bảo đảm không bỏ sót nội dung cần đồng bộ.

## Đồng bộ script giữa các nền tảng

- Khi cập nhật `start.bat`, phải đồng thời cập nhật `start.sh` với thay đổi tương ứng trong cùng lần thay đổi; áp dụng ngược lại khi cập nhật `start.sh`.
- Khi cập nhật `install.ps1`, phải đồng thời cập nhật `install.sh` với thay đổi tương ứng trong cùng lần thay đổi; áp dụng ngược lại khi cập nhật `install.sh`.
- Giữ hành vi, tùy chọn và quy trình tương đương giữa hai nền tảng, sử dụng cú pháp và công cụ phù hợp với từng hệ điều hành.
- Trước khi hoàn tất, kiểm tra cả hai script trong cặp để bảo đảm không bỏ sót nội dung cần đồng bộ.

## Kiểm tra trước khi push code

- Trước mỗi lần push code, phải kiểm tra lại cả sáu file: `install.ps1`, `install.sh`, `start.bat`, `start.sh`, `README.md` và `README_VI.md`.
- Đối chiếu các file này với thay đổi chuẩn bị push để bảo đảm quy trình cài đặt, khởi động, dependency, tham số, URL và hướng dẫn vẫn đúng với mã nguồn hiện tại.
- Nếu cần điều chỉnh, cập nhật các file liên quan trước khi commit và push, tuân thủ quy tắc đồng bộ script và README song ngữ ở trên. Không bắt buộc sửa file nếu nội dung vẫn đúng.
- Chạy các kiểm tra phù hợp với phần đã thay đổi và nêu rõ kiểm tra nào chưa thực hiện được.
