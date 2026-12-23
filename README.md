# etf-reports
코스닥 액티브 ETF PDF 변화 자동화 (GitHub Actions)

## 회사 이름이 바뀐 종목
운용사 PDF와 snapshots.json 은 종목을 이름으로만 적는다. 그래서 `stock_names.py` 가 종목마스터의 {이름: 코드}를 `stock_codes.json` 에 날마다 쌓고, 비교할 때 옛 이름을 같은 코드의 지금 이름으로 바꿔 읽는다(매일, 주간, 5거래일 표와 토요일 주간 그림).
`stock_codes.json` 은 자동으로 만들고 커밋한다. 지우거나 줄을 빼면 그 전에 바뀐 이름을 잇지 못한다.
시험: `python cloud/test_stock_names.py` (네트워크 없음)
