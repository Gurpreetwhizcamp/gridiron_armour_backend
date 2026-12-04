from pathlib import Path
from math import ceil
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query
from sqlalchemy.orm import Session
from sqlalchemy import or_
from app.core.database import get_db
from app.core.security import hash_password, verify_password, make_token
from app.core.config import settings
from app.models import *
from app.schemas import *
from app.deps import current_user, allow_roles, permission
from app.services.giu import import_teams_for_coach
from app.services.payments import create_payment

router=APIRouter()

def page_meta(page, size, total):
    return {"page":page,"page_size":size,"total_records":total,"total_pages":ceil(total/size) if total else 0,
            "has_next":page*size<total,"has_previous":page>1}

@router.post("/auth/register")
def register(data:RegisterIn, db:Session=Depends(get_db)):
    if db.query(User).filter(or_(User.email==data.email,User.username==data.username)).first():
        raise HTTPException(409,"Email or username already exists")
    u=User(full_name=data.full_name,username=data.username,email=data.email,password_hash=hash_password(data.password),role_id=2)
    db.add(u);db.commit();db.refresh(u)
    return {"success":True,"data":{"access_token":make_token(u.id,u.role_id),"token_type":"bearer"}}

@router.post("/auth/login")
def login(data:LoginIn,db:Session=Depends(get_db)):
    u=db.query(User).filter(or_(User.email==data.username_or_email,User.username==data.username_or_email)).first()
    if not u or not verify_password(data.password,u.password_hash): raise HTTPException(401,"Invalid credentials")
    if not u.is_active: raise HTTPException(403,"Account inactive")
    return {"success":True,"data":{"access_token":make_token(u.id,u.role_id),"token_type":"bearer"}}

@router.get("/auth/me")
def me(user=Depends(current_user)):
    return {"success":True,"data":{"id":user.id,"name":user.full_name,"email":user.email,"role_id":user.role_id}}

@router.get("/admin/dashboard")
def dashboard(db:Session=Depends(get_db), user=Depends(allow_roles(1))):
    return {"success":True,"data":{"coaches":db.query(User).filter_by(role_id=2).count(),
        "players":db.query(Player).count(),"teams":db.query(Team).count(),"products":db.query(Product).count(),
        "orders":db.query(Order).count(),"pending_orders":db.query(Order).filter_by(status="Pending").count()}}

@router.get("/admin/coaches")
def coaches(page:int=Query(1,ge=1),page_size:int=Query(10,ge=1,le=100),db:Session=Depends(get_db),user=Depends(allow_roles(1))):
    q=db.query(User).filter_by(role_id=2); total=q.count(); rows=q.order_by(User.id.desc()).offset((page-1)*page_size).limit(page_size).all()
    return {"success":True,"data":[{"id":x.id,"name":x.full_name,"email":x.email,"active":x.is_active} for x in rows],"pagination":page_meta(page,page_size,total)}

@router.post("/admin/colors")
def create_color(data:ColorIn,db:Session=Depends(get_db),user=Depends(permission("catalog.manage"))):
    obj=Color(**data.model_dump());db.add(obj)
    try: db.commit()
    except: db.rollback();raise HTTPException(409,"Color already exists")
    db.refresh(obj);return {"success":True,"data":{"id":obj.id,"name":obj.name,"hex_code":obj.hex_code}}
@router.get("/admin/colors")
def colors(db:Session=Depends(get_db),user=Depends(current_user)):
    return {"success":True,"data":[{"id":x.id,"name":x.name,"hex_code":x.hex_code} for x in db.query(Color).filter_by(is_active=True).all()]}
@router.post("/admin/sizes")
def create_size(data:SizeIn,db:Session=Depends(get_db),user=Depends(permission("catalog.manage"))):
    obj=Size(**data.model_dump());db.add(obj)
    try:db.commit()
    except:db.rollback();raise HTTPException(409,"Size exists")
    db.refresh(obj);return {"success":True,"data":{"id":obj.id}}
@router.get("/admin/sizes")
def sizes(db:Session=Depends(get_db),user=Depends(current_user)):
    return {"success":True,"data":[{"id":x.id,"group":x.group_name,"name":x.name} for x in db.query(Size).filter_by(is_active=True).all()]}
@router.post("/admin/categories")
def category(data:CategoryIn,db:Session=Depends(get_db),user=Depends(permission("catalog.manage"))):
    obj=Category(name=data.name);db.add(obj)
    try:db.commit()
    except:db.rollback();raise HTTPException(409,"Category exists")
    db.refresh(obj);return {"success":True,"data":{"id":obj.id,"name":obj.name}}
@router.get("/admin/categories")
def categories(db:Session=Depends(get_db),user=Depends(current_user)):
    return {"success":True,"data":[{"id":x.id,"name":x.name} for x in db.query(Category).filter_by(is_active=True).all()]}

@router.post("/admin/products")
def create_product(data:ProductIn,db:Session=Depends(get_db),user=Depends(permission("catalog.manage"))):
    p=Product(name=data.name,description=data.description,category_id=data.category_id);db.add(p);db.flush()
    color_map={}
    for cid in set(data.color_ids+[v.color_id for v in data.variants]):
        c=db.get(Color,cid)
        if not c or not c.is_active: raise HTTPException(400,f"Invalid color {cid}")
        pc=ProductColor(product_id=p.id,color_id=cid);db.add(pc);db.flush();color_map[cid]=pc.id
    for v in data.variants:
        if not db.get(Size,v.size_id):raise HTTPException(400,f"Invalid size {v.size_id}")
        db.add(ProductVariant(product_id=p.id,product_color_id=color_map[v.color_id],size_id=v.size_id,
            sku=v.sku,price=v.price,stock_quantity=v.stock_quantity))
    try:db.commit()
    except:db.rollback();raise HTTPException(409,"Duplicate SKU or color/size variant")
    return {"success":True,"message":"Product created","data":{"id":p.id}}

def save_upload(upload:UploadFile):
    ext=Path(upload.filename or "").suffix.lower()
    if ext not in {".jpg",".jpeg",".png",".webp"}:raise HTTPException(400,"Use JPG, PNG or WEBP")
    folder=Path(settings.upload_dir)/"products";folder.mkdir(parents=True,exist_ok=True)
    content=upload.file.read(settings.max_upload_mb*1024*1024+1)
    if len(content)>settings.max_upload_mb*1024*1024:raise HTTPException(413,"Image too large")
    name=f"{uuid4().hex}{ext}";(folder/name).write_bytes(content)
    return f"/uploads/products/{name}"

@router.post("/admin/products/{pid}/images")
def product_images(pid:int,image_type:str=Form(...),files:list[UploadFile]=File(...),db:Session=Depends(get_db),user=Depends(permission("catalog.manage"))):
    p=db.get(Product,pid)
    if not p:raise HTTPException(404,"Product not found")
    if image_type not in ("main","additional"):raise HTTPException(400,"image_type must be main or additional")
    if image_type=="main":db.query(ProductImage).filter_by(product_id=pid,image_type="main").update({"image_type":"additional"})
    result=[]
    for i,f in enumerate(files):
        url=save_upload(f);typ="main" if image_type=="main" and i==0 else "additional"
        x=ProductImage(product_id=pid,image_url=url,image_type=typ,display_order=i);db.add(x);db.flush()
        result.append({"id":x.id,"url":url,"type":typ})
    db.commit();return {"success":True,"data":result}

@router.post("/admin/products/{pid}/colors/{cid}/images")
def color_images(pid:int,cid:int,files:list[UploadFile]=File(...),db:Session=Depends(get_db),user=Depends(permission("catalog.manage"))):
    pc=db.query(ProductColor).filter_by(product_id=pid,color_id=cid).first()
    if not pc:raise HTTPException(404,"Product color not found")
    result=[]
    for i,f in enumerate(files):
        url=save_upload(f);x=ProductColorImage(product_color_id=pc.id,image_url=url,image_type="main" if i==0 else "additional",display_order=i)
        db.add(x);db.flush();result.append({"id":x.id,"url":url,"type":x.image_type})
    db.commit();return {"success":True,"data":result}

@router.get("/admin/products")
def admin_products(page:int=Query(1,ge=1),page_size:int=Query(10,ge=1,le=100),search:str|None=None,db:Session=Depends(get_db),user=Depends(current_user)):
    q=db.query(Product)
    if search:q=q.filter(Product.name.ilike(f"%{search}%"))
    total=q.count();rows=q.order_by(Product.id.desc()).offset((page-1)*page_size).limit(page_size).all()
    return {"success":True,"data":[{"id":x.id,"name":x.name,"active":x.status} for x in rows],"pagination":page_meta(page,page_size,total)}
@router.get("/store/products")
def store_products(page:int=Query(1,ge=1),page_size:int=Query(10,ge=1,le=100),db:Session=Depends(get_db)):
    q=db.query(Product).filter_by(status=True);total=q.count();rows=q.offset((page-1)*page_size).limit(page_size).all()
    data=[]
    for p in rows:
        im=db.query(ProductImage).filter_by(product_id=p.id,image_type="main").first()
        prices=[v.price for v in db.query(ProductVariant).filter_by(product_id=p.id,is_active=True).all()]
        data.append({"id":p.id,"name":p.name,"main_image":im.image_url if im else None,
                     "starting_price":str(min(prices)) if prices else None})
    return {"success":True,"data":data,"pagination":page_meta(page,page_size,total)}
@router.get("/store/products/{pid}")
def store_product_detail(pid:int,db:Session=Depends(get_db)):
    p=db.get(Product,pid)
    if not p or not p.status:raise HTTPException(404,"Product not found")
    imgs=db.query(ProductImage).filter_by(product_id=pid).order_by(ProductImage.display_order).all()
    color_list=[]
    for pc in db.query(ProductColor).filter_by(product_id=pid,is_active=True).all():
        c=db.get(Color,pc.color_id)
        cimgs=db.query(ProductColorImage).filter_by(product_color_id=pc.id).order_by(ProductColorImage.display_order).all()
        vars=db.query(ProductVariant).filter_by(product_color_id=pc.id,is_active=True).all()
        color_list.append({"color_id":c.id,"name":c.name,"hex_code":c.hex_code,
            "images":[{"url":x.image_url,"type":x.image_type} for x in cimgs],
            "sizes":[{"variant_id":v.id,"size_id":v.size_id,"sku":v.sku,"price":str(v.price),
                      "stock":v.stock_quantity,"available":v.stock_quantity>0} for v in vars]})
    return {"success":True,"data":{"id":p.id,"name":p.name,"description":p.description,
        "images":[{"url":x.image_url,"type":x.image_type} for x in imgs],"colors":color_list}}

@router.post("/coach/teams")
def create_team(data:TeamIn,db:Session=Depends(get_db),user=Depends(allow_roles(1,2))):
    code=f"GIA-{uuid4().hex[:8].upper()}"
    t=Team(coach_id=user.id,team_name=data.team_name,team_code=code,state=data.state,conference=data.conference,
           district=data.district,school=data.school,grade=data.grade)
    db.add(t);db.commit();db.refresh(t);return {"success":True,"data":{"id":t.id,"team_code":t.team_code}}
@router.get("/coach/teams")
def my_teams(db:Session=Depends(get_db),user=Depends(allow_roles(1,2))):
    q=db.query(Team)
    if user.role_id!=1:q=q.filter_by(coach_id=user.id)
    return {"success":True,"data":[{"id":t.id,"team_name":t.team_name,"team_code":t.team_code,
        "player_count":db.query(Player).filter_by(team_id=t.id).count()} for t in q.all()]}
@router.post("/coach/teams/{tid}/players")
def add_player(tid:int,data:PlayerIn,db:Session=Depends(get_db),user=Depends(allow_roles(1,2))):
    t=db.get(Team,tid)
    if not t or (user.role_id!=1 and t.coach_id!=user.id):raise HTTPException(404,"Team not found")
    p=Player(team_id=tid,**data.model_dump());db.add(p);db.commit();db.refresh(p)
    return {"success":True,"data":{"id":p.id}}
@router.get("/coach/teams/{tid}/players")
def roster(tid:int,db:Session=Depends(get_db),user=Depends(allow_roles(1,2))):
    t=db.get(Team,tid)
    if not t or (user.role_id!=1 and t.coach_id!=user.id):raise HTTPException(404,"Team not found")
    return {"success":True,"data":[{"id":p.id,"first_name":p.first_name,"last_name":p.last_name,
        "jersey_number":p.jersey_number,"jersey_size":p.jersey_size,"pant_size":p.pant_size,
        "sock_size":p.sock_size,"verification_status":p.verification_status} for p in db.query(Player).filter_by(team_id=tid).all()]}
@router.post("/player/verify/{player_id}")
def verify_player(player_id:int,db:Session=Depends(get_db),user=Depends(current_user)):
    p=db.get(Player,player_id)
    if not p:raise HTTPException(404,"Player not found")
    p.verification_status="Verified";db.commit();return {"success":True,"message":"Player verified"}

@router.post("/coach/giu/import")
def giu_import(giu_email:str,giu_password:str,db:Session=Depends(get_db),user=Depends(allow_roles(1,2))):
    # Password is used only for this mock adapter and is not stored.
    try: imported=import_teams_for_coach(giu_email,giu_password)
    except ValueError as e:raise HTTPException(400,str(e))
    created=[]
    for ext in imported:
        t=Team(coach_id=user.id,team_name=ext["team_name"],team_code=f"GIA-{uuid4().hex[:8].upper()}")
        db.add(t);db.flush()
        for pp in ext["players"]:db.add(Player(team_id=t.id,first_name=pp["first_name"],last_name=pp["last_name"],jersey_number=pp["jersey_number"]))
        created.append({"team_id":t.id,"team_name":t.team_name})
    db.commit();return {"success":True,"message":"Demo GIU import complete","data":created}

@router.post("/admin/uniform-attributes")
def uniform_attribute(uniform_type:str,attribute_name:str,options:list[str],db:Session=Depends(get_db),user=Depends(permission("uniforms.manage"))):
    row=UniformAttribute(uniform_type=uniform_type,attribute_name=attribute_name,options=options)
    db.add(row);db.commit();db.refresh(row);return {"success":True,"data":{"id":row.id}}
@router.get("/uniform-configuration")
def uniform_configuration(db:Session=Depends(get_db)):
    rows=db.query(UniformAttribute).filter_by(is_active=True).all()
    return {"success":True,"data":[{"id":x.id,"uniform_type":x.uniform_type,"attribute":x.attribute_name,"options":x.options} for x in rows]}
@router.post("/coach/teams/{tid}/uniform-designs")
def save_design(tid:int,uniform_type:str,home_away:str,design_data:dict,db:Session=Depends(get_db),user=Depends(allow_roles(1,2))):
    t=db.get(Team,tid)
    if not t or (user.role_id!=1 and t.coach_id!=user.id):raise HTTPException(404,"Team not found")
    if home_away not in ("Home","Away"):raise HTTPException(400,"home_away must be Home or Away")
    d=UniformDesign(team_id=tid,uniform_type=uniform_type,home_away=home_away,design_data=design_data)
    db.add(d);db.commit();db.refresh(d);return {"success":True,"data":{"design_id":d.id}}
@router.post("/coach/teams/{tid}/curated-products/{pid}")
def curate(tid:int,pid:int,db:Session=Depends(get_db),user=Depends(allow_roles(1,2))):
    t=db.get(Team,tid)
    if not t or (user.role_id!=1 and t.coach_id!=user.id):raise HTTPException(404,"Team not found")
    if not db.get(Product,pid):raise HTTPException(404,"Product not found")
    if not db.query(TeamCuratedProduct).filter_by(team_id=tid,product_id=pid).first():
        db.add(TeamCuratedProduct(team_id=tid,product_id=pid));db.commit()
    return {"success":True,"message":"Product curated (not added to cart)"}
@router.get("/teams/{tid}/curated-products")
def curated(tid:int,db:Session=Depends(get_db)):
    rows=db.query(TeamCuratedProduct).filter_by(team_id=tid).all()
    return {"success":True,"data":[{"product_id":r.product_id,"name":db.get(Product,r.product_id).name} for r in rows]}

@router.post("/cart/store-items")
def cart_store(data:CartStoreIn,db:Session=Depends(get_db),user=Depends(current_user)):
    v=db.query(ProductVariant).filter_by(id=data.variant_id,is_active=True).with_for_update().first()
    if not v:raise HTTPException(404,"Variant not found")
    if v.stock_quantity<data.quantity:raise HTTPException(409,"Insufficient stock")
    cart=db.query(Cart).filter_by(user_id=user.id,status="active").first()
    if not cart:cart=Cart(user_id=user.id);db.add(cart);db.flush()
    db.add(CartItem(cart_id=cart.id,item_type="store",variant_id=v.id,quantity=data.quantity,unit_price=v.price))
    db.commit();return {"success":True,"message":"Store item added","cart_id":cart.id}
@router.post("/cart/uniform-items")
def cart_uniform(data:CartUniformIn,db:Session=Depends(get_db),user=Depends(allow_roles(1,2))):
    t=db.get(Team,data.team_id)
    if not t or (user.role_id!=1 and t.coach_id!=user.id):raise HTTPException(404,"Team not found")
    d=db.get(UniformDesign,data.design_id)
    if not d or d.team_id!=t.id or d.uniform_type!=data.uniform_type or d.home_away!=data.home_away:
        raise HTTPException(400,"Design does not match team/type/home-away")
    if len(set(data.player_ids))!=len(data.player_ids) or not data.player_ids:raise HTTPException(400,"Select unique players")
    players=db.query(Player).filter(Player.team_id==t.id,Player.id.in_(data.player_ids)).all()
    if len(players)!=len(data.player_ids):raise HTTPException(400,"One or more players do not belong to this team")
    if any(not getattr(p, {"Jersey":"jersey_size","Pants":"pant_size","Socks":"sock_size"}.get(data.uniform_type,"jersey_size")) for p in players):
        raise HTTPException(400,"Selected players have missing sizes")
    cart=db.query(Cart).filter_by(user_id=user.id,status="active").first()
    if not cart:cart=Cart(user_id=user.id);db.add(cart);db.flush()
    qty=len(players)
    db.add(CartItem(cart_id=cart.id,item_type="uniform",team_id=t.id,design_id=d.id,uniform_type=data.uniform_type,
        home_away=data.home_away,player_ids=data.player_ids,quantity=qty,unit_price=data.unit_price))
    db.commit();return {"success":True,"data":{"quantity":qty,"line_total":str(data.unit_price*qty)}}

@router.get("/cart")
def get_cart(db:Session=Depends(get_db),user=Depends(current_user)):
    c=db.query(Cart).filter_by(user_id=user.id,status="active").first()
    if not c:return {"success":True,"data":{"items":[],"subtotal":"0.00"}}
    items=db.query(CartItem).filter_by(cart_id=c.id).all()
    total=sum(float(x.unit_price)*x.quantity for x in items)
    return {"success":True,"data":{"items":[{"id":x.id,"type":x.item_type,"quantity":x.quantity,
        "unit_price":str(x.unit_price),"line_total":str(float(x.unit_price)*x.quantity)} for x in items],"subtotal":f"{total:.2f}"}}
@router.post("/checkout")
def checkout(data:CheckoutIn,db:Session=Depends(get_db),user=Depends(current_user)):
    c=db.query(Cart).filter_by(user_id=user.id,status="active").first()
    if not c:raise HTTPException(400,"Cart is empty")
    items=db.query(CartItem).filter_by(cart_id=c.id).all()
    if not items:raise HTTPException(400,"Cart is empty")
    # Revalidate variant stock and calculate exclusively on the server.
    subtotal=0.0
    for it in items:
        if it.item_type=="store":
            v=db.query(ProductVariant).filter_by(id=it.variant_id,is_active=True).with_for_update().first()
            if not v or v.stock_quantity<it.quantity:raise HTTPException(409,"Product stock changed; review cart")
            it.unit_price=v.price
        subtotal+=float(it.unit_price)*it.quantity
    order=Order(user_id=user.id,status="Payment Processing",subtotal=subtotal,total=subtotal,
        shipping_name=data.shipping_name,shipping_email=data.shipping_email,shipping_address=data.shipping_address)
    db.add(order);db.flush()
    for it in items:
        desc=f"{it.item_type} item"
        db.add(OrderItem(order_id=order.id,item_type=it.item_type,description_snapshot=desc,quantity=it.quantity,
            unit_price=it.unit_price,line_total=float(it.unit_price)*it.quantity))
        if it.item_type=="store":
            v=db.get(ProductVariant,it.variant_id);v.stock_quantity-=it.quantity
    payment=create_payment(order.id,subtotal)
    db.add(Payment(order_id=order.id,provider=payment["provider"],provider_reference=payment["reference"],status=payment["status"]))
    order.status="Paid" if payment["status"]=="Paid" else "Payment Processing"
    c.status="checked_out"
    db.commit()
    return {"success":True,"data":{"order_id":order.id,"status":order.status,"subtotal":f"{subtotal:.2f}","payment":payment}}

@router.get("/orders")
def orders(db:Session=Depends(get_db),user=Depends(current_user)):
    q=db.query(Order)
    if user.role_id!=1:q=q.filter_by(user_id=user.id)
    return {"success":True,"data":[{"id":o.id,"status":o.status,"total":str(o.total)} for o in q.order_by(Order.id.desc()).all()]}
@router.get("/admin/orders")
def admin_orders(db:Session=Depends(get_db),user=Depends(allow_roles(1))):
    return {"success":True,"data":[{"id":o.id,"user_id":o.user_id,"status":o.status,"total":str(o.total)} for o in db.query(Order).order_by(Order.id.desc()).all()]}
@router.patch("/admin/orders/{oid}/status")
def order_status(oid:int,status:str,db:Session=Depends(get_db),user=Depends(allow_roles(1))):
    o=db.get(Order,oid)
    if not o:raise HTTPException(404,"Order not found")
    if status not in {"Pending","Processing","Shipped","Delivered","Cancelled","Refunded"}:raise HTTPException(400,"Invalid status")
    o.status=status;db.commit();return {"success":True,"message":"Order status updated"}
