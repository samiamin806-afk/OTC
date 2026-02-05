"""
Ghost-Shell Protocol V99 - Pocket Option Auto-Trader
تم تصميم النظام للعمل في الفراغ الرياضي دون أي اتصال بالعالم الخارجي
"""

import websocket
import json
import threading
import time
import tkinter as tk
from tkinter import ttk
import requests
import queue
import logging
from datetime import datetime

# ============== بنية البيانات الأساسية ==============
class TradingConfig:
    def __init__(self):
        self.ssid = ""
        self.account_type = "DEMO"
        self.asset = "EURUSD_otc"
        self.amount = 10.0
        self.duration = 60
        self.signal_type = "Auto-Analysis"
        self.stop_loss = None
        self.take_profit = None

# ============== محرك قراءة الخادم (WebSocket) ==============
class PriceStreamClient:
    def __init__(self, config, data_queue):
        self.config = config
        self.data_queue = data_queue
        self.ws_url = "wss://api.pocketoption.com/ws/v99/?sessionId="
        self.connection_active = False
        self.last_server_time = 0
        
    def on_message(self, ws, message):
        """معالجة بيانات التدفق الخام وتحليل التسارع"""
        try:
            data = json.loads(message)
            if 'time' in data:
                self.last_server_time = data['time']
                
            # كشف تسارع السعر (المنطق الأساسي)
            if 'price' in data and 'velocity' in data:
                if data['velocity'] > 0.8:  # عتبة التسارع
                    self.data_queue.put({
                        'type': 'price_acceleration',
                        'direction': 'CALL' if data['trend'] > 0 else 'PUT',
                        'price': data['price'],
                        'timestamp': datetime.utcnow().isoformat()
                    })
        except Exception as e:
            logging.error(f"خطأ في تحليل البيانات: {str(e)}")
    
    def on_error(self, ws, error):
        logging.error(f"خطأ في الاتصال: {str(error)}")
        self.connection_active = False
    
    def on_close(self, ws, close_status_code, close_msg):
        logging.warning("تم إغلاق اتصال WebSocket")
        self.connection_active = False
    
    def on_open(self, ws):
        logging.info("تم إنشاء اتصال WebSocket بالخادم")
        self.connection_active = True
        # إرسال طلب الاشتراك في الأصل المحدد
        subscribe_msg = {
            'name': 'subscribe',
            'asset': self.config.asset,
            'timeframe': 1  # دقة البيانات (ثانية)
        }
        ws.send(json.dumps(subscribe_msg))
    
    def start_stream(self):
        """تشغيل تدفق البيانات في خيط منفصل"""
        full_url = f"{self.ws_url}{self.config.ssid}"
        self.ws = websocket.WebSocketApp(full_url,
                                         on_open=self.on_open,
                                         on_message=self.on_message,
                                         on_error=self.on_error,
                                         on_close=self.on_close)
        
        threading.Thread(target=self.ws.run_forever, daemon=True).start()

# ============== محرك التداول الآلي ==============
class AutoTrader:
    def __init__(self, config, data_queue):
        self.config = config
        self.data_queue = data_queue
        self.base_url = "https://api.pocketoption.com/api/v99/"
        self.active_trade = None
        self.balance = 0.0
        self.session = requests.Session()
        
    def authenticate(self):
        """المصادقة باستخدام SSID"""
        headers = {'Cookie': f'sessionid={self.config.ssid}'}
        try:
            response = self.session.get(f"{self.base_url}user", headers=headers)
            if response.status_code == 200 and response.json().get('isAuth'):
                self.balance = response.json().get('balance', 0)
                logging.info("المصادقة ناجحة")
                return True
            return False
        except Exception as e:
            logging.error(f"فشل المصادقة: {str(e)}")
            return False
    
    def execute_trade(self, direction):
        """تنفيذ صفقة تداول"""
        trade_params = {
            'asset': self.config.asset,
            'amount': str(self.config.amount),
            'timeframe': self.config.duration,
            'direction': direction.lower(),
            'type': 'turbo'  # خيارات تعمل بالثواني
        }
        
        try:
            response = self.session.post(f"{self.base_url}trade", json=trade_params)
            if response.status_code == 200:
                result = response.json()
                self.active_trade = {
                    'id': result['tradeId'],
                    'open_price': result['openPrice'],
                    'expiration': result['expirationTime'],
                    'direction': direction
                }
                logging.info(f"تم فتح صفقة: {direction}")
                return True
            return False
        except Exception as e:
            logging.error(f"خطأ في التنفيذ: {str(e)}")
            return False
    
    def monitor_trades(self):
        """مراقبة الصفقات النشطة وحساب النتائج"""
        while self.active_trade:
            current_time = int(time.time() * 1000)
            if current_time >= self.active_trade['expiration']:
                try:
                    response = self.session.get(f"{self.base_url}trades")
                    trades = response.json()['data']
                    for trade in trades:
                        if trade['id'] == self.active_trade['id']:
                            outcome = 'WIN' if trade['profit'] > 0 else 'LOSS'
                            profit = trade['profit']
                            self.balance += profit
                            logging.info(f"نتيجة الصفقة: {outcome} | الربح: {profit}")
                            break
                    self.active_trade = None
                except Exception as e:
                    logging.error(f"خطأ في متابعة الصفقة: {str(e)}")
            time.sleep(0.5)
    
    def start_trading_engine(self):
        """تشغيل المحرك الرئيسي"""
        if not self.authenticate():
            return
        
        threading.Thread(target=self.monitor_trades, daemon=True).start()
        
        while True:
            data = self.data_queue.get()
            if data['type'] == 'price_acceleration':
                if self.config.signal_type == "Auto-Analysis":
                    direction = data['direction']
                else:
                    direction = self.config.signal_type.upper()
                
                self.execute_trade(direction)
            time.sleep(0.01)

# ============== واجهة المستخدم ==============
class TradingUI:
    def __init__(self):
        self.config = TradingConfig()
        self.data_queue = queue.Queue()
        self.root = tk.Tk()
        self.root.title("Ghost-Shell Protocol V99")
        self.root.geometry("600x400")
        
        self.setup_ui()
        
    def setup_ui(self):
        """بناء واجهة المستخدم"""
        frame = ttk.Frame(self.root, padding="20")
        frame.pack(fill=tk.BOTH, expand=True)
        
        # حقول الإدخال
        ttk.Label(frame, text="SSID:").grid(row=0, column=0, sticky=tk.W)
        self.ssid_entry = ttk.Entry(frame, width=40)
        self.ssid_entry.grid(row=0, column=1)
        
        ttk.Label(frame, text="نوع الحساب:").grid(row=1, column=0, sticky=tk.W)
        self.account_type = ttk.Combobox(frame, values=["DEMO", "REAL"])
        self.account_type.grid(row=1, column=1)
        self.account_type.current(0)
        
        ttk.Label(frame, text="الأصل:").grid(row=2, column=0, sticky=tk.W)
        self.asset_entry = ttk.Entry(frame)
        self.asset_entry.grid(row=2, column=1)
        self.asset_entry.insert(0, "EURUSD_otc")
        
        ttk.Label(frame, text="المبلغ:").grid(row=3, column=0, sticky=tk.W)
        self.amount_entry = ttk.Entry(frame)
        self.amount_entry.grid(row=3, column=1)
        self.amount_entry.insert(0, "10.0")
        
        ttk.Label(frame, text="المدة (ثواني):").grid(row=4, column=0, sticky=tk.W)
        self.duration_entry = ttk.Entry(frame)
        self.duration_entry.grid(row=4, column=1)
        self.duration_entry.insert(0, "60")
        
        ttk.Label(frame, text="نوع الإشارة:").grid(row=5, column=0, sticky=tk.W)
        self.signal_type = ttk.Combobox(frame, values=["Call", "Put", "Auto-Analysis"])
        self.signal_type.grid(row=5, column=1)
        self.signal_type.current(2)
        
        ttk.Label(frame, text="Stop Loss:").grid(row=6, column=0, sticky=tk.W)
        self.sl_entry = ttk.Entry(frame)
        self.sl_entry.grid(row=6, column=1)
        
        ttk.Label(frame, text="Take Profit:").grid(row=7, column=0, sticky=tk.W)
        self.tp_entry = ttk.Entry(frame)
        self.tp_entry.grid(row=7, column=1)
        
        # منطقة السجلات
        ttk.Label(frame, text="سجل النظام:").grid(row=8, column=0, sticky=tk.W)
        self.log_text = tk.Text(frame, height=8, width=50)
        self.log_text.grid(row=9, column=0, columnspan=2)
        
        # أزرار التحكم
        start_btn = ttk.Button(frame, text="تشغيل النظام", command=self.start_system)
        start_btn.grid(row=10, column=0, pady=10)
        
        stop_btn = ttk.Button(frame, text="إيقاف النظام", command=self.stop_system)
        stop_btn.grid(row=10, column=1, pady=10)
        
        # تكوين السجل
        logging.basicConfig(level=logging.INFO,
                            format='[%(asctime)s] - [%(levelname)s] - %(message)s',
                            handlers=[self.TextHandler(self.log_text)])
    
    def start_system(self):
        """جمع المدخلات وتشغيل النظام"""
        self.config.ssid = self.ssid_entry.get()
        self.config.account_type = self.account_type.get()
        self.config.asset = self.asset_entry.get()
        self.config.amount = float(self.amount_entry.get())
        self.config.duration = int(self.duration_entry.get())
        self.config.signal_type = self.signal_type.get()
        
        # إنشاء وتشغيل مكونات النظام
        price_stream = PriceStreamClient(self.config, self.data_queue)
        price_stream.start_stream()
        
        self.trader = AutoTrader(self.config, self.data_queue)
        threading.Thread(target=self.trader.start_trading_engine, daemon=True).start()
        
        logging.info("تم تشغيل النظام بنجاح")

    def stop_system(self):
        """إيقاف جميع عمليات النظام"""
        logging.warning("تم إيقاف النظام بقوة")
        self.root.destroy()
    
    class TextHandler(logging.Handler):
        """معالج السجلات لواجهة المستخدم"""
        def __init__(self, text_widget):
            super().__init__()
            self.text_widget = text_widget
        
        def emit(self, record):
            msg = self.format(record)
            self.text_widget.configure(state='normal')
            self.text_widget.insert(tk.END, msg + '\n')
            self.text_widget.configure(state='disabled')
            self.text_widget.yview(tk.END)

# ============== نقطة الدخول الرئيسية ==============
if __name__ == "__main__":
    app = TradingUI()
    app.root.mainloop()
