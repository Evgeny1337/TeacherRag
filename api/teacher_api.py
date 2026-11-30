from ninja import NinjaAPI

from api.teacher_router import teacher_router
from api.update_router import update_router

api = NinjaAPI()
api.add_router("/teacher", teacher_router)
api.add_router("/update", update_router)
