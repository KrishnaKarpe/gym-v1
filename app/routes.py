import csv
import hmac
import io
import json
import os
import secrets
import time
import uuid
from datetime import datetime
from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, send_file, session, url_for)
from .utils import (today, timestamp, new_id, parse_date, parse_money,
                    money_text, bool_text, normalize_name, csv_safe)
from .services import membership_for_member, next_membership_start, payment_total_for_month, audit


LOCKOUT_SECONDS = 300
MAX_LOGIN_ATTEMPTS = 5


def register_routes(app):
    _preview_store = {}

    def authenticated():
        if not session.get("authenticated"):
            return False
        last = session.get("last_activity")
        timeout = app.config["SESSION_INACTIVITY_MINUTES"] * 60
        if last and time.time() - last > timeout:
            session.clear()
            return False
        session["last_activity"] = time.time()
        return True

    def require_auth():
        if not authenticated():
            return redirect(url_for("login", next=request.path))

    @app.before_request
    def csrf_and_auth():
        if request.endpoint and request.endpoint not in {"login", "static", "logout"}:
            if request.endpoint and request.path.startswith("/"):
                if not authenticated() and request.endpoint not in {"login"}:
                    if request.method != "GET":
                        abort(403)
                    return redirect(url_for("login", next=request.path))
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            if request.endpoint not in {"login"}:
                supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
                if not supplied or not hmac.compare_digest(supplied, session.get("csrf_token", "")):
                    abort(403)

    @app.context_processor
    def template_context():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(32)
        return {"csrf_token": session["csrf_token"], "currency": app.config["CURRENCY_LABEL"], "authenticated": authenticated()}

    @app.route("/login", methods=["GET","POST"])
    def login():
        if request.method == "GET":
            if authenticated():
                return redirect(url_for("dashboard"))
            return render_template("login.html")
        now = time.time()
        lock_until = session.get("lock_until", 0)
        if now < lock_until:
            flash("Login temporarily unavailable. Try again later.", "error")
            return render_template("login.html"), 429
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        username_ok = hmac.compare_digest(username, app.config["ADMIN_USERNAME"])
        password_ok = hmac.compare_digest(password, app.config["ADMIN_PASSWORD"])
        if username_ok and password_ok:
            session.clear()
            session["authenticated"] = True
            session["last_activity"] = time.time()
            session["csrf_token"] = secrets.token_hex(32)
            session.pop("login_attempts", None)
            session.pop("lock_until", None)
            return redirect(url_for("dashboard"))
        attempts = session.get("login_attempts", 0) + 1
        session["login_attempts"] = attempts
        if attempts >= MAX_LOGIN_ATTEMPTS:
            session["lock_until"] = now + LOCKOUT_SECONDS
        flash("Invalid username or password.", "error")
        return render_template("login.html"), 401

    @app.route("/logout", methods=["POST"])
    def logout():
        supplied = request.form.get("csrf_token")
        if supplied and hmac.compare_digest(supplied, session.get("csrf_token","")):
            session.clear()
        return redirect(url_for("login"))

    def members_rows(include_archived=False):
        storage = app.extensions["storage"]
        rows = storage.read("members.csv")
        if not include_archived:
            rows = [r for r in rows if r["is_archived"].lower() != "true"]
        club_types = {r["club_type_id"]:r["name"] for r in storage.read("club_types.csv")}
        tags = {r["tag_id"]:r["name"] for r in storage.read("tags.csv")}
        member_tags = storage.read("member_tags.csv")
        payments = storage.read("payments.csv")
        attendance = storage.read("attendance.csv")
        result = []
        for r in rows:
            mid = r["member_id"]
            member_tag_names = [tags[x["tag_id"]] for x in member_tags if x["member_id"] == mid and x["tag_id"] in tags]
            mp = [p for p in payments if p["member_id"] == mid and p["is_void"].lower() != "true"]
            recent_payment = max(mp, key=lambda p:p["payment_date"]) if mp else None
            ma = [a for a in attendance if a["member_id"] == mid]
            recent_attendance = max(ma, key=lambda a:a["attendance_date"]) if ma else None
            ms = membership_for_member(app, mid)
            result.append({**r, "club_name":club_types.get(r["club_type_id"],"Unassigned"), "tag_names":member_tag_names,
                           "membership":ms, "recent_payment":recent_payment, "recent_attendance":recent_attendance})
        return result

    @app.route("/")
    @app.route("/members")
    def dashboard():
        storage = app.extensions["storage"]
        day = today(app)
        all_members = members_rows(False)
        active_count = sum(r["member_status"]=="active" for r in all_members)
        inactive_count = len(all_members)-active_count
        memberships = [r["membership"]["status"] for r in all_members]
        attendance = storage.read("attendance.csv")
        attendance_today = sum(a["attendance_date"] == day.isoformat() for a in attendance)
        summaries = {
            "total":len(all_members), "active":active_count, "inactive":inactive_count,
            "current":sum(s in {"Current","Expiring soon"} for s in memberships),
            "expiring":sum(s=="Expiring soon" for s in memberships),
            "expired":sum(s=="Expired" for s in memberships),
            "attendance_today":attendance_today,
            "payments_month":payment_total_for_month(app),
        }

        search = request.args.get("q","").strip().casefold()
        status = request.args.get("status","")
        club = request.args.get("club","")
        tag = request.args.get("tag","")
        membership_filter = request.args.get("membership","")
        archived = request.args.get("archived","")=="1"
        rows = members_rows(archived) if archived else all_members
        if search:
            rows=[r for r in rows if search in r["full_name"].casefold() or search in r["phone"].casefold() or search in r["member_id"].casefold()]
        if status:
            rows=[r for r in rows if r["member_status"]==status]
        if club:
            rows=[r for r in rows if r["club_type_id"]==club]
        if tag:
            rows=[r for r in rows if tag in r["tag_names"]]
        if membership_filter:
            mapping={"current":"Current","expiring":"Expiring soon","expired":"Expired","none":"No membership","future":"Not started"}
            desired=mapping.get(membership_filter,membership_filter)
            rows=[r for r in rows if r["membership"]["status"]==desired]

        sort=request.args.get("sort","name")
        reverse=request.args.get("dir","asc")=="desc"
        sort_keys={"name":lambda r:r["full_name"].casefold(),"expiry":lambda r:r["membership"]["expiry"] or "","id":lambda r:r["member_id"]}
        rows=sorted(rows,key=sort_keys.get(sort,sort_keys["name"]),reverse=reverse)
        try:
            page=max(1,int(request.args.get("page","1")))
        except ValueError:
            page=1
        per_page=20
        total_pages=max(1,(len(rows)+per_page-1)//per_page)
        page=min(page,total_pages)
        paged=rows[(page-1)*per_page:page*per_page]
        clubs=storage.read("club_types.csv")
        tags=storage.read("tags.csv")
        return render_template("dashboard.html", summaries=summaries, members=paged, page=page, total_pages=total_pages,
                               clubs=clubs, tags=tags, args=request.args)

    @app.route("/members/new", methods=["GET","POST"])
    def member_new():
        storage=app.extensions["storage"]
        clubs=storage.read("club_types.csv")
        tags=storage.read("tags.csv")
        if request.method=="POST":
            name=request.form.get("full_name","").strip()
            if not name:
                flash("Full name is required.","error")
                return render_template("member_form.html",member=None,clubs=clubs,tags=tags),400
            members=storage.read("members.csv")
            phone=request.form.get("phone","").strip()
            member_id=new_id("MEM")
            ts=timestamp(app)
            row={"member_id":member_id,"full_name":name,"phone":phone,"join_date":parse_date(request.form.get("join_date")).isoformat() if parse_date(request.form.get("join_date")) else today(app).isoformat(),
                 "member_status":request.form.get("member_status","active"),"club_type_id":request.form.get("club_type_id",""),
                 "notes":request.form.get("notes",""),"is_archived":"false","created_at":ts,"updated_at":ts}
            members.append(row)
            selected=request.form.getlist("tag_ids")
            mt=storage.read("member_tags.csv")
            mt.extend({"member_id":member_id,"tag_id":tag_id,"created_at":ts} for tag_id in selected)
            storage.write_many({"members.csv":members,"member_tags.csv":mt})
            audit(app,"member_created",member_id,f"Created member {name}")
            flash("Member created.","success")
            return redirect(url_for("member_profile",member_id=member_id))
        return render_template("member_form.html",member=None,clubs=clubs,tags=tags)

    @app.route("/members/<member_id>")
    def member_profile(member_id):
        storage=app.extensions["storage"]
        members=storage.read("members.csv")
        member=next((r for r in members if r["member_id"]==member_id),None)
        if not member: abort(404)
        clubs={r["club_type_id"]:r["name"] for r in storage.read("club_types.csv")}
        tags={r["tag_id"]:r["name"] for r in storage.read("tags.csv")}
        mt=[r for r in storage.read("member_tags.csv") if r["member_id"]==member_id]
        member={**member,"club_name":clubs.get(member["club_type_id"],"Unassigned"),"tag_names":[tags[r["tag_id"]] for r in mt if r["tag_id"] in tags],
                "membership":membership_for_member(app,member_id)}
        payments=[r for r in storage.read("payments.csv") if r["member_id"]==member_id]
        memberships=[r for r in storage.read("memberships.csv") if r["member_id"]==member_id]
        attendance=[r for r in storage.read("attendance.csv") if r["member_id"]==member_id]
        audits=[r for r in storage.read("audit_log.csv") if r["member_id"]==member_id]
        return render_template("member_profile.html",member=member,payments=payments,memberships=memberships,attendance=attendance,audits=audits)

    @app.route("/members/<member_id>/edit", methods=["GET","POST"])
    def member_edit(member_id):
        storage=app.extensions["storage"]
        members=storage.read("members.csv")
        member=next((r for r in members if r["member_id"]==member_id),None)
        if not member: abort(404)
        clubs=storage.read("club_types.csv")
        tags=storage.read("tags.csv")
        mt=storage.read("member_tags.csv")
        selected={r["tag_id"] for r in mt if r["member_id"]==member_id}
        if request.method=="POST":
            name=request.form.get("full_name","").strip()
            if not name:
                flash("Full name is required.","error")
                return render_template("member_form.html",member=member,clubs=clubs,tags=tags,selected=selected),400
            phone=request.form.get("phone","").strip()
            join=parse_date(request.form.get("join_date"))
            for r in members:
                if r["member_id"]==member_id:
                    r.update(full_name=name,phone=phone,join_date=join.isoformat() if join else r["join_date"],
                             member_status=request.form.get("member_status",r["member_status"]),club_type_id=request.form.get("club_type_id",""),
                             notes=request.form.get("notes",""),updated_at=timestamp(app))
            mt=[r for r in mt if r["member_id"]!=member_id]
            ts=timestamp(app)
            mt.extend({"member_id":member_id,"tag_id":tag_id,"created_at":ts} for tag_id in request.form.getlist("tag_ids"))
            storage.write_many({"members.csv":members,"member_tags.csv":mt})
            audit(app,"member_edited",member_id,f"Edited member {name}")
            flash("Member updated.","success")
            return redirect(url_for("member_profile",member_id=member_id))
        return render_template("member_form.html",member=member,clubs=clubs,tags=tags,selected=selected)

    @app.route("/members/<member_id>/<action>",methods=["POST"])
    def member_action(member_id,action):
        storage=app.extensions["storage"]
        members=storage.read("members.csv")
        member=next((r for r in members if r["member_id"]==member_id),None)
        if not member: abort(404)
        if action=="status":
            member["member_status"]=request.form.get("member_status","active")
            member["updated_at"]=timestamp(app)
            audit(app,"member_status_changed",member_id,f"Member status set to {member['member_status']}")
        elif action=="archive":
            member["is_archived"]="true"
            member["updated_at"]=timestamp(app)
            audit(app,"member_archived",member_id,"Member archived")
        elif action=="unarchive":
            member["is_archived"]="false"
            member["updated_at"]=timestamp(app)
            audit(app,"member_unarchived",member_id,"Member unarchived")
        else:
            abort(404)
        storage.write("members.csv",members)
        flash("Member updated.","success")
        return redirect(request.referrer or url_for("dashboard"))

    @app.route("/payments/new", methods=["GET","POST"])
    def payment_new():
        storage=app.extensions["storage"]
        members=storage.read("members.csv")
        member_id=request.args.get("member_id") or request.form.get("member_id","")
        if request.method=="POST":
            if request.form.get("confirmed")!="1":
                return render_template("payment_confirm.html", form=request.form, overlap=_overlap_warning(app,member_id,
                    parse_date(request.form.get("start_date")),parse_date(request.form.get("expiry_date")))),202
            member=next((r for r in members if r["member_id"]==member_id),None)
            if not member: flash("Member not found.","error"); return redirect(url_for("payment_new"))
            payment_date=parse_date(request.form.get("payment_date"))
            start=parse_date(request.form.get("start_date"))
            expiry=parse_date(request.form.get("expiry_date"))
            amount=parse_money(request.form.get("amount"))
            if not all([payment_date,start,expiry]) or expiry<start or not amount:
                flash("Enter valid dates and a positive amount with no more than two decimal places.","error")
                return redirect(request.referrer or url_for("payment_new",member_id=member_id))
            payments=storage.read("payments.csv"); memberships=storage.read("memberships.csv")
            payment_id=new_id("PAY"); membership_id=new_id("MSH"); ts=timestamp(app)
            payments.append({"payment_id":payment_id,"member_id":member_id,"payment_date":payment_date.isoformat(),
                             "amount":money_text(amount),"payment_method":request.form.get("payment_method","Cash"),
                             "transaction_reference":request.form.get("transaction_reference",""),"notes":request.form.get("notes",""),
                             "is_void":"false","void_reason":"","created_at":ts})
            memberships.append({"membership_id":membership_id,"member_id":member_id,"payment_id":payment_id,
                                "start_date":start.isoformat(),"expiry_date":expiry.isoformat(),"is_void":"false","created_at":ts})
            storage.write_many({"payments.csv":payments,"memberships.csv":memberships})
            audit(app,"payment_created",member_id,f"Payment {payment_id} created for {money_text(amount)}")
            audit(app,"membership_created",member_id,f"Membership {membership_id} {start.isoformat()} to {expiry.isoformat()}")
            flash("Payment and membership recorded.","success")
            return redirect(url_for("payment_receipt",payment_id=payment_id))
        return render_template("payment_form.html",members=[m for m in members if m["is_archived"].lower()!="true"],
                               member_id=member_id,default_start=next_membership_start(app,member_id) if member_id else today(app).isoformat(),
                               today=today(app).isoformat())

    def _overlap_warning(app,member_id,start,expiry):
        if not member_id or not start or not expiry:
            return False
        for p in app.extensions["storage"].read("memberships.csv"):
            if p["member_id"]==member_id and p["is_void"].lower()!= "true":
                ps=parse_date(p["start_date"]); pe=parse_date(p["expiry_date"])
                if ps and pe and start<=pe and expiry>=ps:
                    return True
        return False

    @app.route("/payments/<payment_id>/receipt")
    def payment_receipt(payment_id):
        storage=app.extensions["storage"]
        payment=next((r for r in storage.read("payments.csv") if r["payment_id"]==payment_id),None)
        if not payment: abort(404)
        member=next((r for r in storage.read("members.csv") if r["member_id"]==payment["member_id"]),None)
        period=next((r for r in storage.read("memberships.csv") if r["payment_id"]==payment_id),None)
        return render_template("payment_receipt.html",payment=payment,member=member,period=period)

    @app.route("/payments/<payment_id>/void",methods=["POST"])
    def payment_void(payment_id):
        storage=app.extensions["storage"]
        payments=storage.read("payments.csv")
        payment=next((r for r in payments if r["payment_id"]==payment_id),None)
        if not payment: abort(404)
        reason=request.form.get("reason","").strip()
        if not reason:
            flash("A void reason is required.","error")
            return redirect(request.referrer or url_for("member_profile",member_id=payment["member_id"]))
        memberships=storage.read("memberships.csv")
        payment["is_void"]="true"; payment["void_reason"]=reason
        for membership in memberships:
            if membership["payment_id"]==payment_id:
                membership["is_void"]="true"
        storage.write_many({"payments.csv":payments,"memberships.csv":memberships})
        audit(app,"payment_voided",payment["member_id"],f"Voided payment {payment_id}: {reason}")
        flash("Payment and linked membership voided.","success")
        return redirect(url_for("member_profile",member_id=payment["member_id"]))

    @app.route("/attendance",methods=["GET","POST"])
    def attendance():
        storage=app.extensions["storage"]
        members=storage.read("members.csv")
        if request.method=="POST":
            member_id=request.form.get("member_id","")
            attendance_date=parse_date(request.form.get("attendance_date"))
            if not attendance_date or attendance_date>today(app):
                flash("Enter a valid date that is not in the future.","error")
                return redirect(url_for("attendance"))
            rows=storage.read("attendance.csv")
            if any(r["member_id"]==member_id and r["attendance_date"]==attendance_date.isoformat() for r in rows):
                flash("Attendance is already recorded for this member and date.","error")
                return redirect(url_for("attendance"))
            member=next((r for r in members if r["member_id"]==member_id),None)
            if not member:
                flash("Member not found.","error")
                return redirect(url_for("attendance"))
            ms=membership_for_member(app,member_id)
            rows.append({"attendance_id":new_id("ATT"),"member_id":member_id,"attendance_date":attendance_date.isoformat(),
                         "check_in_time":request.form.get("check_in_time","").strip(),"notes":request.form.get("notes","").strip(),
                         "source":"manual","import_batch_id":"","created_at":timestamp(app)})
            storage.write("attendance.csv",rows)
            audit(app,"attendance_created",member_id,f"Attendance recorded for {attendance_date.isoformat()}")
            flash("Attendance recorded." + (" Membership is not current." if ms["status"] in {"Expired","No membership"} else ""),"success")
            return redirect(url_for("attendance"))
        date_filter=request.args.get("date","")
        rows=storage.read("attendance.csv")
        if date_filter:
            rows=[r for r in rows if r["attendance_date"]==date_filter]
        names={r["member_id"]:r["full_name"] for r in members}
        rows=sorted(rows,key=lambda r:(r["attendance_date"],r["created_at"]),reverse=True)
        return render_template("attendance.html",attendance=rows,names=names,members=members,today=today(app).isoformat())

    @app.route("/attendance/import",methods=["GET","POST"])
    def attendance_import():
        storage=app.extensions["storage"]
        members=storage.read("members.csv")
        if request.method=="POST":
            source=request.files.get("json_file")
            pasted=request.form.get("json_text","").strip()
            default_date=parse_date(request.form.get("default_date"))
            raw=pasted
            filename=source.filename if source and source.filename else ""
            if source:
                if source.content_length and source.content_length>2*1024*1024:
                    flash("JSON upload exceeds 2 MB.","error")
                    return redirect(url_for("attendance_import"))
                raw=source.read(2*1024*1024+1).decode("utf-8","replace")
                if len(raw.encode("utf-8"))>2*1024*1024:
                    flash("JSON upload exceeds 2 MB.","error")
                    return redirect(url_for("attendance_import"))
            try:
                data=json.loads(raw)
            except json.JSONDecodeError as exc:
                flash(f"Invalid JSON: {exc.msg}.","error")
                return redirect(url_for("attendance_import"))
            if not isinstance(data,list):
                flash("JSON must contain an array.","error")
                return redirect(url_for("attendance_import"))
            preview=[]
            for index,item in enumerate(data):
                row={"index":index,"raw":item,"status":"ok","message":"","member_id":item.get("member_id","") if isinstance(item,dict) else ""}
                if not isinstance(item,dict):
                    row.update(status="invalid",message="Each item must be a JSON object."); preview.append(row); continue
                date_value=parse_date(item.get("attendance_date")) if item.get("attendance_date") else default_date
                if not date_value or date_value>today(app):
                    row.update(status="invalid",message="Valid, non-future attendance date required.")
                check=item.get("check_in_time","")
                if check:
                    try: datetime.strptime(check,"%H:%M")
                    except ValueError: row.update(status="invalid",message="Check-in time must be HH:MM.")
                supplied_id=row["member_id"]
                member=None
                if supplied_id:
                    member=next((m for m in members if m["member_id"]==supplied_id),None)
                    if not member:
                        row.update(status="invalid",message="Unknown member ID; no name fallback allowed.")
                    elif item.get("name") and normalize_name(item["name"])!=normalize_name(member["full_name"]):
                        row.update(status="invalid",message="Member ID and name do not match.")
                else:
                    matches=[m for m in members if normalize_name(m["full_name"])==normalize_name(item.get("name",""))]
                    if len(matches)==1:
                        member=matches[0]; row["member_id"]=member["member_id"]
                    elif len(matches)>1:
                        row.update(status="ambiguous",message="Multiple members have this name.")
                    else:
                        row.update(status="invalid",message="Unknown name.")
                preview.append(row)
            preview_id=uuid.uuid4().hex
            _preview_store[preview_id]=(time.time(),preview,default_date.isoformat() if default_date else "",filename)
            for old_id,(created,_,_,_) in list(_preview_store.items()):
                if time.time()-created>1800: del _preview_store[old_id]
            return redirect(url_for("attendance_import_preview",preview_id=preview_id))
        return render_template("attendance_import.html")

    @app.route("/attendance/import/<preview_id>",methods=["GET","POST"])
    def attendance_import_preview(preview_id):
        if preview_id not in _preview_store:
            abort(404)
        created,preview,default_date,filename=_preview_store[preview_id]
        if time.time()-created>1800:
            del _preview_store[preview_id]; abort(404)
        storage=app.extensions["storage"]
        members=storage.read("members.csv")
        if request.method=="POST":
            return redirect(url_for("attendance_import_save",preview_id=preview_id))
        return render_template("attendance_preview.html",preview=preview,members=members,preview_id=preview_id,default_date=default_date,filename=filename)

    @app.route("/attendance/import/<preview_id>/save",methods=["POST"])
    def attendance_import_save(preview_id):
        if preview_id not in _preview_store:
            abort(404)
        _,preview,default_date,filename=_preview_store[preview_id]
        storage=app.extensions["storage"]
        storage.lock.acquire()
        try:
            rows=storage.read("attendance.csv")
            existing={(r["member_id"],r["attendance_date"]) for r in rows}
            batch=set()
            to_add=[]
            for item in preview:
                index=str(item["index"])
                if request.form.get(f"exclude_{index}")=="1":
                    continue
                selected=request.form.get(f"member_{index}",item["member_id"])
                member_id=selected or item["member_id"]
                raw=item["raw"]
                if not isinstance(raw,dict): continue
                date_value=parse_date(raw.get("attendance_date")) if raw.get("attendance_date") else parse_date(default_date)
                if not member_id or not date_value or date_value>today(app):
                    return render_template("attendance_preview.html",preview=preview,members=storage.read("members.csv"),preview_id=preview_id,default_date=default_date,filename=filename),400
                key=(member_id,date_value.isoformat())
                if key in existing or key in batch:
                    flash("Duplicate attendance must be resolved before import.","error")
                    return redirect(url_for("attendance_import_preview",preview_id=preview_id))
                batch.add(key)
                to_add.append({"attendance_id":new_id("ATT"),"member_id":member_id,"attendance_date":date_value.isoformat(),
                               "check_in_time":str(raw.get("check_in_time","")),"notes":str(raw.get("notes","")),
                               "source":"json_import","import_batch_id":uuid.uuid4().hex[:12].upper(),"created_at":timestamp(app)})
            if not to_add:
                flash("No attendance rows were selected.","error")
                return redirect(url_for("attendance_import_preview",preview_id=preview_id))
            batch_id=to_add[0]["import_batch_id"]
            for row in to_add: row["import_batch_id"]=batch_id
            rows.extend(to_add)
            storage.write("attendance.csv",rows)
            history=storage.read("import_history.csv")
            history.append({"import_batch_id":batch_id,"source_filename":filename,"accepted_count":str(len(to_add)),
                            "skipped_count":str(len(preview)-len(to_add)), "created_at":timestamp(app)})
            storage.write("import_history.csv",history)
            audit(app,"attendance_import","",f"Imported {len(to_add)} attendance rows")
        finally:
            storage.lock.release()
        del _preview_store[preview_id]
        flash(f"Imported {len(to_add)} attendance record(s).","success")
        return redirect(url_for("attendance"))

    @app.route("/reports")
    def reports():
        return render_template("reports.html")

    @app.route("/reports/payments.csv")
    def export_payments():
        start=request.args.get("start",""); end=request.args.get("end","")
        rows=app.extensions["storage"].read("payments.csv")
        rows=[r for r in rows if r["is_void"].lower()!= "true" and (not start or r["payment_date"]>=start) and (not end or r["payment_date"]<=end)]
        return csv_download("payments.csv",["payment_id","member_id","payment_date","amount","payment_method","transaction_reference","notes"],rows)

    @app.route("/reports/attendance.csv")
    def export_attendance():
        start=request.args.get("start",""); end=request.args.get("end","")
        rows=app.extensions["storage"].read("attendance.csv")
        rows=[r for r in rows if (not start or r["attendance_date"]>=start) and (not end or r["attendance_date"]<=end)]
        return csv_download("attendance.csv",["attendance_id","member_id","attendance_date","check_in_time","notes","source","import_batch_id"],rows)

    @app.route("/reports/members.csv")
    def export_members():
        rows=members_rows(False)
        output=[{"member_id":r["member_id"],"full_name":r["full_name"],"phone":r["phone"],"member_status":r["member_status"],
                 "club_type":r["club_name"],"tags":"; ".join(r["tag_names"]),"membership_status":r["membership"]["status"],
                 "expiry_date":r["membership"]["expiry"]} for r in rows]
        return csv_download("members.csv",["member_id","full_name","phone","member_status","club_type","tags","membership_status","expiry_date"],output)

    def csv_download(filename,fields,rows):
        out=io.StringIO(newline="")
        writer=csv.DictWriter(out,fieldnames=fields,extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key:csv_safe(row.get(key,"")) for key in fields})
        response=app.response_class(out.getvalue(),mimetype="text/csv")
        response.headers["Content-Disposition"]=f'attachment; filename="{filename}"'
        return response

    @app.route("/settings",methods=["GET","POST"])
    def settings():
        storage=app.extensions["storage"]
        clubs=storage.read("club_types.csv"); tags=storage.read("tags.csv")
        if request.method=="POST":
            kind=request.form.get("kind")
            name=request.form.get("name","").strip()
            if kind in {"club","tag"} and name:
                filename="club_types.csv" if kind=="club" else "tags.csv"
                rows=storage.read(filename); ts=timestamp(app)
                item_id=request.form.get("item_id","")
                action=request.form.get("action","")
                id_field="club_type_id" if kind=="club" else "tag_id"
                if action=="toggle":
                    row=next((r for r in rows if r[id_field]==item_id),None)
                elif action=="rename":
                    row=next((r for r in rows if r[id_field]==item_id),None)
                    if row:
                        row["name"]=name; row["updated_at"]=ts
                else:
                    id_field="club_type_id" if kind=="club" else "tag_id"
                    prefix="CLUB" if kind=="club" else "TAG"
                    rows.append({id_field:new_id(prefix),"name":name,"is_active":"true","created_at":ts,"updated_at":ts})
                if action=="toggle" and row:
                    row["is_active"]="false" if row["is_active"].lower()=="true" else "true"; row["updated_at"]=ts
                storage.write(filename,rows)
                audit(app,f"{kind}_changed","",f"{action or 'created'} {kind}: {name}")
                flash("Setting updated.","success")
            return redirect(url_for("settings"))
        return render_template("settings.html",clubs=clubs,tags=tags,backup_count=len([n for n in os.listdir(app.config["BACKUP_DIR"]) if n.endswith(".zip")]))

    @app.route("/backup/create",methods=["POST"])
    def backup_create():
        try:
            path=app.extensions["storage"].create_backup()
            audit(app,"backup_created","","Manual backup created")
            flash("Backup created.","success")
            return send_file(path,as_attachment=True,download_name=os.path.basename(path))
        except Exception as exc:
            flash(str(exc),"error")
            return redirect(url_for("settings"))

    @app.route("/backup/restore",methods=["POST"])
    def backup_restore():
        if request.form.get("confirmed")!="yes":
            flash("Type YES to confirm restore.","error")
            return redirect(url_for("settings"))
        uploaded=request.files.get("backup")
        if not uploaded:
            flash("Choose a backup zip file.","error")
            return redirect(url_for("settings"))
        try:
            current=app.extensions["storage"].restore_backup(uploaded.stream)
            audit(app,"backup_restored","","Data restored")
            flash("Backup restored successfully.","success")
        except Exception as exc:
            flash(str(exc),"error")
        return redirect(url_for("settings"))

    @app.route("/attendance/sample.json")
    def attendance_sample():
        sample=[{"member_id":"MEM-EXAMPLE","attendance_date":"2026-12-16","check_in_time":"08:30","notes":"Morning batch"},
                {"name":"Example Member","attendance_date":"2026-12-16","check_in_time":"18:15","notes":""}]
        response=app.response_class(json.dumps(sample,ensure_ascii=False,indent=2),mimetype="application/json")
        response.headers["Content-Disposition"]="attachment; filename=lifefit-attendance-sample.json"
        return response
