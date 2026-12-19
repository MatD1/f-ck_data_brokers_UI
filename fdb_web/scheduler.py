"""Internal scheduler: the CLI's routine without an external cron daemon."""
from datetime import datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler


class RoutineScheduler:
    """Run service.routine periodically. Never sends mail or reads IMAP."""

    def __init__(self, ui_service, interval, limit, initial_delay, logger, timezone='UTC'):
        self.service = ui_service
        self.interval = max(60, int(interval))
        self.limit = max(1, min(100, int(limit)))
        self.initial_delay = max(0, int(initial_delay))
        self.logger = logger
        self.last_result = {}
        self.last_error = ''
        self.scheduler = BackgroundScheduler(timezone=timezone)
        now = datetime.now(self.scheduler.timezone)
        self.scheduler.add_job(
            self._run,
            'interval',
            seconds=self.interval,
            next_run_time=now + timedelta(seconds=self.initial_delay),
            id='fdb-auto-routine',
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
            replace_existing=True,
        )

    def _run(self):
        try:
            result = self.service.routine({'limit': self.limit})
            self.last_result = {
                'new_brokers': result.get('new_brokers', 0),
                'letters_written': result.get('letters_written', 0),
                'forms_waiting': result.get('forms_waiting', 0),
                'reminders_written': result.get('reminders_written', 0),
                'complaints_ready': result.get('complaints_ready', 0),
                'waiting_to_send': result.get('waiting_to_send', 0),
            }
            self.last_error = ''
            self.logger.info(
                'Scheduled routine: new_brokers=%s letters=%s forms_waiting=%s reminders=%s complaints=%s waiting=%s',
                self.last_result['new_brokers'], self.last_result['letters_written'],
                self.last_result['forms_waiting'], self.last_result['reminders_written'],
                self.last_result['complaints_ready'], self.last_result['waiting_to_send'])
        except Exception as problem:  # keep the scheduler alive
            self.last_error = (str(problem) or type(problem).__name__)[:240]
            self.logger.warning('Scheduled routine failed: %s', type(problem).__name__)

    def start(self):
        if not self.scheduler.running:
            self.scheduler.start()
        return self

    def stop(self):
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)

    def info(self):
        job = self.scheduler.get_job('fdb-auto-routine')
        next_run = getattr(job, 'next_run_time', None) if job else None
        return {
            'enabled': True,
            'interval_seconds': self.interval,
            'limit': self.limit,
            'initial_delay_seconds': self.initial_delay,
            'next_run': int(next_run.timestamp()) if next_run else 0,
            'last_result': self.last_result,
            'last_error': self.last_error,
        }
