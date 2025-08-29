# Deploy to Render — Sub Scheduler

1) צרו ריפו חדש ב-GitHub והעלו את התיקיה הזאת (כל הקבצים).
2) ב-Render: New -> Web Service -> Connect repository -> בחרו את הריפו.
3) Branch: main, Runtime: Python. Render יזהה את requirements.txt.
4) Start Command: כבר מופיע ב-render.yaml:  
   gunicorn app:app --bind 0.0.0.0:$PORT
5) לחצו Deploy. אחרי דקה-שתיים תקבלו כתובת קבועה.

### מבנה
- app.py — אפליקציית Flask
- templates/ — קבצי HTML
- data/ — קבצי CSV (ניתן לערוך אחרי דיפלוי דרך הווב או להעלות עדכונים בקוד)
- requirements.txt — חבילות
- render.yaml — תצורת Blueprint ל-Render
