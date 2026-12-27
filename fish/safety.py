"""Persistent stop shared by the simulator and the isolated, offline assistant."""
from . import assist, db


def cancel_pending(conn):
    # Never replay an uncertain network call on resume or after a restart.
    conn.execute("UPDATE channels SET enabled=0 WHERE enabled=1")
    conn.execute("UPDATE models SET enabled=0 WHERE enabled=1")
    conn.execute("UPDATE outbox SET status='cancelled' WHERE status='pending'")
    conn.execute("UPDATE outbox SET status='unknown' WHERE status='running'")
    conn.execute("""UPDATE chat_receipts SET status='cancelled', partial='{}'
                    WHERE status IN ('running','retry')""")


def set_pause(paused: bool):
    # Serialize transitions with workers claiming tasks. Persist the stop first,
    # release it last. If interrupted, startup cancels stale tasks again.
    with db.tx() as conn:
        if paused == assist.is_paused():
            return
        if paused:
            assist.save_pause(True)
        cancel_pending(conn)
        db.audit(conn, '', '安全控制', '紧急暂停，已停用模型与外发通知，取消排队任务'
                 if paused else '已恢复本地处理，模型与外发通知仍需单独启用')
        if not paused:
            assist.save_pause(False)
