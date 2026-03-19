from sqlalchemy import Column, Integer, String, ForeignKey, Text
from database import Base

class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    mode = Column(String)
    message = Column(Text)
    response = Column(Text)