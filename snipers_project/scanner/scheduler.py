
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
import subprocess
from datetime import datetime

def run_scanner():
    print(f"\n🕐 [{datetime.now().strftime('%Y-%m-%d %H:%M')}] Iniciando scan S&P 500...")
    subprocess.run(["python", "scanner/snipers_scanner.py"])

def start_scheduler():
    scheduler = BlockingScheduler(timezone="America/New_York")

    # Scan principal: lunes a viernes, 20 min después del cierre (16:20 NY)
    scheduler.add_job(run_scanner, CronTrigger(day_of_week="mon-fri", hour=16, minute=20), id="daily_close")

    # Scan pre-mercado: lunes a viernes a las 9:00 NY (apertura)
    scheduler.add_job(run_scanner, CronTrigger(day_of_week="mon-fri", hour=9, minute=0), id="pre_market")

    print("="*50)
    print("  🚀 SNIPERS SCHEDULER ACTIVO")
    print("  Pre-market:  Lun-Vie 09:00 NY")
    print("  Post-cierre: Lun-Vie 16:20 NY")
    print("="*50)

    print("\n▶️  Ejecutando scan inicial ahora...")
    run_scanner()

    try:
        scheduler.start()
    except KeyboardInterrupt:
        scheduler.shutdown()
        print("\n⛔ Scheduler detenido.")

if __name__ == "__main__":
    start_scheduler()
