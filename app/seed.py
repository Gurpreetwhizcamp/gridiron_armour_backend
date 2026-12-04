from app.core.database import Base,engine,SessionLocal
from app.core.security import hash_password
from app.models import *

Base.metadata.create_all(bind=engine)
db=SessionLocal()
try:
    for rid,name in [(1,"superadmin"),(2,"coach"),(3,"player")]:
        if not db.get(Role,rid):db.add(Role(id=rid,name=name))
    db.flush()
    codes=["catalog.manage","uniforms.manage","orders.manage","users.manage","teams.manage"]
    for code in codes:
        p=db.query(Permission).filter_by(code=code).first()
        if not p: p=Permission(code=code);db.add(p);db.flush()
        if not db.query(RolePermission).filter_by(role_id=1,permission_id=p.id).first():
            db.add(RolePermission(role_id=1,permission_id=p.id))
    for rid,code in [(2,"teams.manage"),(2,"uniforms.manage"),(2,"orders.manage")]:
        p=db.query(Permission).filter_by(code=code).first()
        if not db.query(RolePermission).filter_by(role_id=rid,permission_id=p.id).first():
            db.add(RolePermission(role_id=rid,permission_id=p.id))
    users=[
      ("Demo Superadmin","admin","admin@gridiron.test","Admin@12345",1),
      ("Demo Coach","coach","coach@gridiron.test","Coach@12345",2),
      ("Demo Player","player","player@gridiron.test","Player@12345",3)]
    for full,username,email,pw,rid in users:
        if not db.query(User).filter_by(email=email).first():
            db.add(User(full_name=full,username=username,email=email,password_hash=hash_password(pw),role_id=rid))
    db.flush()
    if not db.query(Color).count():
        db.add_all([Color(name="Black",hex_code="#000000"),Color(name="White",hex_code="#FFFFFF"),
                    Color(name="Red",hex_code="#FF0000"),Color(name="Blue",hex_code="#0000FF")])
    if not db.query(Size).count():
        db.add_all([Size(group_name="Adult",name=x) for x in ["S","M","L","XL"]]+
                   [Size(group_name="Youth",name=x) for x in ["S","M","L"]])
    if not db.query(Category).count():
        db.add_all([Category(name="Sleeves"),Category(name="Spats")])
    db.flush()
    coach=db.query(User).filter_by(email="coach@gridiron.test").first()
    if not db.query(Team).filter_by(coach_id=coach.id).first():
        team=Team(coach_id=coach.id,team_name="Demo Eagles",team_code="GIA-DEMO01",state="CA",conference="West",school="Demo High",grade="Varsity")
        db.add(team);db.flush()
        db.add_all([Player(team_id=team.id,first_name="Alex",last_name="Morgan",jersey_number="7",jersey_size="M",pant_size="L",sock_size="M"),
                    Player(team_id=team.id,first_name="Jordan",last_name="Lee",jersey_number="12",jersey_size="L",pant_size="L",sock_size="L")])
    db.commit()
    print("Seed completed. Demo accounts: admin@gridiron.test / Admin@12345; coach@gridiron.test / Coach@12345; player@gridiron.test / Player@12345")
finally:db.close()
if __name__=="__main__":pass
