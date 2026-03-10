"""Route registry — all API routers."""
from app.routes.auth import router as auth_router, user_router
from app.routes.employees import router as employee_router, dept_router
from app.routes.onboarding import router as onboarding_router
from app.routes.offboarding import router as offboarding_router
from app.routes.tasks import router as task_router
from app.routes.devices import router as device_router
from app.routes.training import router as training_router
from app.routes.webhooks import router as webhook_router
from app.routes.dashboard import dashboard_router, notification_router
from app.routes.m365 import router as m365_router
from app.routes.email import router as email_router
from app.routes.bulk_import import router as import_router
from app.routes.assignments import router as assignment_router

all_routers = [
    auth_router,
    user_router,
    employee_router,
    dept_router,
    onboarding_router,
    offboarding_router,
    task_router,
    device_router,
    training_router,
    webhook_router,
    dashboard_router,
    notification_router,
    m365_router,
    email_router,
    import_router,
    assignment_router,
]
