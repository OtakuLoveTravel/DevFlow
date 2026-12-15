"""生产入口：沿用完整应用，在500 MB实例中单独限制报表计算并发。"""
import tempfile
from task_center.core.database import DATA_DIR
from task_center.main import app
from task_center.request_limits import ReportConcurrencyMiddleware

# Browser multipart uploads must spill to the data disk, not the container's small tmpfs.
tempfile.tempdir = str(DATA_DIR/'tmp')
app.add_middleware(ReportConcurrencyMiddleware,max_concurrent_reports=1)
