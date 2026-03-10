import asyncio
from app.database import engine
from sqlalchemy import text

async def check_schema():
    async with engine.connect() as conn:
        result = await conn.execute(text(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_name='departments' ORDER BY ordinal_position"
        ))
        print("Departments table schema:")
        for row in result:
            print(f"  {row[0]}: {row[1]}")
        
        result2 = await conn.execute(text(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_name='employees' AND column_name IN ('id', 'department_id', 'manager_id') "
            "ORDER BY ordinal_position"
        ))
        print("\nEmployees table ID columns:")
        for row in result2:
            print(f"  {row[0]}: {row[1]}")

asyncio.run(check_schema())
