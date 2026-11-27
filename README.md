# Market Alerts Bot (Free)

Har market day 9:16 se 9:50 tak **har minute live prices** `live/` folder mein save hoti hain, aur 3:40 PM pe closing snapshot.
Claude inhe seedha padh leta hai, toh live check-ins mein fresh price milega. Laptop band ho tab bhi chalega. Koi paisa nahi lagta.
Telegram notifications optional hain.

## Setup (ek baar, ~15 minute)

### 1. (Optional) Telegram bot banao
Notification nahi chahiye toh ye step aur step 3 skip karo.
1. Telegram mein **@BotFather** search karo, `/newbot` bhejo.
2. Koi bhi naam do (jaise `EPIC Market Alerts`), username ke end mein `bot` hona chahiye.
3. BotFather ek **token** dega (jaise `7123456789:AAH...`). Copy kar lo.
4. Apne naye bot ko khol ke **Start** dabao aur koi bhi message bhejo (jaise `hi`).
5. Browser mein kholo: `https://api.telegram.org/bot<TOKEN>/getUpdates`
   Usme `"chat":{"id":123456789` dikhega. Ye number tumhara **chat id** hai.

### 2. GitHub repo banao
1. github.com pe naya repo banao, naam `market-alerts`, **Public** rakhna (Claude bina login ke prices padh sake, isliye). Prices public data hai, aur Telegram token Secrets mein safe rehta hai, code mein nahi.
2. Is folder ki saari files upload karo (`.github/workflows/alerts.yml` bhi, folder structure same rakhna).

### 3. (Optional) Secrets daalo
Repo > **Settings > Secrets and variables > Actions > New repository secret**:
- `TELEGRAM_BOT_TOKEN` = BotFather wala token
- `TELEGRAM_CHAT_ID` = chat id number

### 4. Test karo
Repo > **Actions > Market Alerts > Run workflow**, mode `test` rakh ke chalao.
Telegram set kiya hai toh phone pe "Test: Market alerts bot kaam kar raha hai." aayega.
Logs mein har stock ka price aur uska time dikhega. Market hours mein test karoge toh dikhega ki data kitna fresh hai.

Bas. Ab Mon-Fri apne aap chalega.

## Roz ka kaam

`watchlist.json` edit karo (GitHub app ya website se, phone pe bhi ho jaata hai):

```json
"intraday": [
  { "symbol": "DLF", "bias": "BUY" },
  { "symbol": "ASIANPAINT", "bias": "SELL" }
]
```
- `symbol` = NSE symbol (jaise TATASTEEL, HDFCBANK)
- `bias` = `BUY` ya `SELL`
- Previous close, opening range, SL aur targets bot khud nikaal leta hai.

Paper trades `paper` list mein hain. Naya add karna ho toh wahi format copy karo.

## Claude live prices kaise padhta hai
- Har minute: `live/YYYY-MM-DD/HHMM.json` (jaise `live/2026-11-30/0932.json`)
- Sabse latest: `live/latest.json`
- Har file mein price, price ka time, previous close, day open/high/low, aur opening range (9:15-9:29) hota hai.

## Telegram rules (agar on kiya ho)
- Opening range = 9:15 se 9:29 ka high/low
- BUY: price OR-high ke upar aur previous close ke upar. SELL: OR-low ke neeche aur previous close ke neeche.
- SL = OR ka doosra side ya 1%, jo tight ho. T1 = 1.5x risk, T2 = 2.5x risk.
- 2% se zyada gap bias ke against = cancel
- Trigger se 1.5% aage nikal gaya = "chase mat karo"
- Nifty 0.7% se zyada against = alert nahi
- Price 10 min se purana = alert nahi
- Ek stock pe ek hi alert. 9:45 pe status message.

## Dhyan rakhna
- Data Yahoo Finance ka free public feed hai. Kabhi kabhi 1-2 minute late ho sakta hai, isliye order se pehle broker app pe price dekhna.
- GitHub ka schedule kabhi kabhi 5-15 minute late start hota hai. Bot opening range baad mein bhi candles se nikaal leta hai, toh dikkat nahi.
- Public repo pe GitHub Actions ke minutes free aur unlimited hain.
- GitHub 60 din tak repo mein koi activity na ho toh schedule band kar deta hai. Bot roz commit karta hai, toh ye problem nahi aayegi.
- Holdings ya koi aur stock bhi track karna ho toh `watchlist.json` ki `track` list mein symbol daal do.
- Ye research tool hai, SEBI-registered advice nahi.
