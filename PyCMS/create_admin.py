# create_admin.py
import asyncio
from core.db import AsyncSessionLocal, engine, Base
from core.models import User
from core.security import get_password_hash

async def create_first_admin():
    # Nos aseguramos de que la tabla de usuarios exista
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        admin = User(
            username="admin", # Tu usuario
            email="admin@devsaco.com",
            password_hash=get_password_hash("123456") # Tu contraseña de prueba
        )
        session.add(admin)
        await session.commit()
        print("✅ Administrador creado con éxito.")

if __name__ == "__main__":
    asyncio.run(create_first_admin())
