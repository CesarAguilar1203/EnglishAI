from sqlalchemy import Column, Integer, String, Text
from database import Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True)
    password = Column(String)

    level = Column(String, default="A2")
    total_messages = Column(Integer, default=0)
    common_errors = Column(Text, default="")