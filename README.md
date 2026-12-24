# Theo dõi giá tài sản

Trang web tĩnh (tab Giá và tab DCA mô phỏng đầu tư định kỳ) theo dõi giá DCDS, VESAF (quỹ mở), E1VFVN30 và FUEVFVND (ETF), Bitcoin và vàng nhẫn DOJI.

- `fetch_data.py` lấy giá từ Fmarket, Vietcap, CoinGecko và 24HMoney, ghi vào `data/`. Vietcap lỗi thì lấy giá ETF phiên gần nhất từ 24HMoney.
- `history/gold_history.json` lưu lịch sử giá vàng DOJI (nguồn không có lịch sử).
- Phiên bản hiện tại: v1.7.0 (ghi ở chân trang, `index.html`). Tạo bởi Trương Quốc Cường.
- GitHub Actions (`.github/workflows/update.yml`) chạy lúc 8:31, 13:31 và 19:31 giờ Việt Nam mỗi ngày, rồi đăng trang lên GitHub Pages. Có thể chạy tay ở tab Actions → "Run workflow".
