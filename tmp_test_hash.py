from passlib.context import CryptContext
c = CryptContext(schemes=['bcrypt'], deprecated='auto')
print('hash:', c.hash('test'))
print('verify:', c.verify('test', c.hash('test')))
