# Báo cáo sửa free_side và kiểm thử dry-run CYJ

Ngày: 28/11/2026. Máy chạy kiểm thử: JetBot `nano-4gb-jp45`, Python 3.6.9.

## Kết quả

- **21/21 ca dry-run PASS** ở lượt cuối.
- **123/123 unit/regression tests PASS**, khoảng 4,94 giây.
- Thêm **6 test hồi quy** cho phép đổi occupancy sang độ thoáng.
- `allow_motion` của runtime thật được kiểm tra là **false** trước và sau dry-run.

## Bản sửa

`build_compact_world()` hiện tính độ thoáng giống LocalPlanner:

```python
mid = len(bins) // 2
left = 1.0 - sum(bins[:mid]) / max(1, mid)
right = 1.0 - sum(bins[mid + 1:]) / max(1, len(bins) - mid - 1)
```

Bin giữa được loại khỏi trung bình hai bên. Khi không có bins, hàm dùng left_open/right_open nếu có, mặc định hai bên bằng nhau.

Với `[0.95, 0.85, 0.5, 0.05, 0.02]`: trái thoáng 0,10; phải thoáng 0,965; **free_side=right**.

Lượt đầu đạt 19/21: dữ liệu free_side đã đúng nhưng Decision Model chỉ trả stop ở cả hai ca phục hồi. Đã bổ sung quy tắc phục hồi trong system prompt: lùi 0,5 giây rồi quay về phía free_side 0,6 giây; nếu center thì dừng. Lượt sau xác nhận model thật trả đúng hai hướng, sequencer thực thi cả bước né và bước stop còn lại.

## Phạm vi dry-run

Chạy Agent, ToolRouter, LocalPlanner và ActionSequencer thật trong tiến trình mô phỏng riêng. Safety của tiến trình này ghi MotionCommand vào bộ nhớ; không khởi tạo động cơ, camera hay I2C. `allow_motion=True` chỉ tồn tại trong đối tượng Safety giả lập để kiểm thử thứ tự hành động. Runtime điều khiển phần cứng giữ `allow_motion=False`.

Các ca phủ định, tự sửa lời, mục tiêu và phục hồi gọi Decision Model thật qua `http://127.0.0.1:8777/v1`. Không bơm dữ liệu cảm biến giả vào runtime đang điều khiển phần cứng.

## Chi tiết từng ca

| Ca kiểm thử | Kết quả | Các bước thực thi trong mô phỏng / hướng trống | Thời gian toàn ca (s) |
|---|---|---|---|
| Đi thẳng | PASS | forward | 0.301 |
| Đi lùi | PASS | backward | 0.306 |
| Rẽ trái | PASS | left | 0.306 |
| Rẽ phải | PASS | right | 0.306 |
| Tiến → trái → lùi | PASS | forward → left → backward | 1.104 |
| Tiến 2 giây → trái | PASS | forward → left | 2.713 |
| Tiến nửa giây → dừng | PASS | forward → stop | 0.811 |
| Đừng rẽ trái | PASS | Không chuyển động | 1.494 |
| Tự sửa tiến thành rẽ phải | PASS | right | 1.612 |
| Báo cáo trạng thái | PASS | Không chuyển động | 0.001 |
| Quét rồi tới ghế xuất hiện sau đó | PASS | scan → go_to | 8.017 |
| Ngắt chuỗi bằng lệnh mới | PASS | forward → right | 0.810 |
| Dừng khẩn cấp bằng giọng nói | PASS | forward | 0.153 |
| Tiến đến khoảng cách dừng | PASS | forward_until_obstacle | 0.211 |
| Khóa chuyển động | PASS | FAILED(motion_locked), không thực thi bước nào | 0.011 |
| Trái bị chắn, phải thoáng | PASS | free_side=right | 0.000 |
| Phải bị chắn, trái thoáng | PASS | free_side=left | 0.000 |
| Lấy trung bình nửa ảnh | PASS | free_side=left | 0.000 |
| Hai bên cân bằng | PASS | free_side=center | 0.000 |
| Tái lập kế hoạch né phải | PASS | forward → backward → right → stop | 2.805 |
| Tái lập kế hoạch né trái | PASS | forward → backward → left → stop | 2.712 |

## Giới hạn nghiệm thu

- Đây là dry-run, chưa xác nhận hướng quay thực tế của bánh xe hay hiệu quả né vật cản trên sàn.
- Các thời gian trong bảng gồm thời gian chạy bước giả lập và chờ sự kiện; không phải riêng độ trễ suy luận.
- Lệnh dừng trong mô phỏng mất **1.78 ms** cho Agent.submit hoàn tất; đáp ứng <5ms nhưng chưa đạt mục tiêu toàn đường dừng <1ms.
- Các lần suy luận được ghi riêng trong JSON; độ trễ model vẫn chưa chứng minh đạt <400ms.
- Bạn đề cập hai điểm vận hành nhưng nội dung gửi chỉ mô tả mục A; báo cáo này xử lý bug A và các ca dry-run liên quan.

## Chạy lại trên JetBot

```bash
cd /home/jetbot/CYJ
python3 scripts/test_pipeline_dry_run.py --dry-run
python3 -m unittest tests.test_decision_pipeline.TestCompactWorldOccupancy -v
sh scripts/run_tests.sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Dữ liệu gốc: `CYJ_Pipeline_Dry_Run_Results.json`. Kết quả lượt đầu được giữ trong `CYJ_Pipeline_Dry_Run_Initial_Results.json`.
