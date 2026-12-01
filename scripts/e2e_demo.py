#!/usr/bin/env python3
"""端到端演示：M1 数据接入 → M2 数据治理 → M3 学生画像 → M4 学业预警 → M5 职业推荐 → M6 数据服务。

用法（先启动 platform_server，绑定已有管理员，关闭独立职业演示模式）：

    $env:PLATFORM_CAREER_DEMO = "0"
    $env:PLATFORM_ADMIN_PASSWORD = "AdminPassword123!"
    .\\build\\develop-check\\platform_server.exe 8090
    py -3 scripts/e2e_demo.py 8090

可选参数：

    --password      管理员密码（默认读 PLATFORM_ADMIN_PASSWORD，没有则 AdminPassword123!）
    --term          指标学期（默认 2026-fall）
    --skip-career   跳过 M5
    --skip-m6       跳过 M6 数据服务链路

仅用于隔离的样例库。重跑会复用导入批次、岗位和服务配置，并重新验证授权。
失败时会打印失败的步骤、请求方法和路径、HTTP 状态与响应体，退出码为 1。
"""

import argparse
import http.client
import json
import os
import sys
import time

MODULES = "/api/modules"
M1 = MODULES + "/data-ingestion"
M2 = MODULES + "/data-governance"
M3 = MODULES + "/student-profile"
M4 = MODULES + "/academic-alerts"
M5 = MODULES + "/career-recommendation"
M6 = MODULES + "/data-services"

STUDENT = "9101"
AT_RISK = "9102"
OUTSIDE = "9103"
APPLICANT_ORG = "college-cs"
STUDENTS = [
    (STUDENT, "林示例", "软件工程", "演示软工01", APPLICANT_ORG),
    (AT_RISK, "陈示例", "软件工程", "演示软工01", APPLICANT_ORG),
    (OUTSIDE, "周示例", "数据科学", "演示数科01", "college-data"),
]

# xh/cj 是源字段，靠 M1 的字段映射转成 student_id/score；
# attendance/credit 本身就是标准字段，M2 直接聚合。
RECORDS = [
    {"xh": STUDENT, "cj": "92", "attendance": 96, "credit": 4},
    {"xh": STUDENT, "cj": "88", "attendance": 94, "credit": 4},
    {"xh": AT_RISK, "cj": "48", "attendance": 62, "credit": 3},
    {"xh": AT_RISK, "cj": "54", "attendance": 58, "credit": 3},
    {"xh": OUTSIDE, "cj": "78", "attendance": 91, "credit": 4},
    {"xh": OUTSIDE, "cj": "82", "attendance": 89, "credit": 4},
    {"xh": STUDENT, "cj": "105"},
]

SERVICE_NAME = "e2e_student_profile"
SERVICE_VERSION = "v1"
# 申请人需要 grants.apply（数据管理员没有该权限），批准人需要 grants.approve。
APPLICANT = "e2e_college"
APPROVER = "e2e_approver"
USER_PASSWORD = "e2e-user-password"
CAREER_CENTER = "e2e_career_center"
CAREER_STUDENT = "e2e_student_9101"
CAREER_JOB = "软件开发实习生（画像联动）"
PENDING_PURPOSE = "汇报样例·现场审批学生画像"


class HttpFailure(RuntimeError):
    def __init__(self, method, path, status, body):
        self.method = method
        self.path = path
        self.status = status
        self.body = body
        super().__init__(f"{method} {path} -> {status}: {body[:200]}")


class Client:
    def __init__(self, port):
        self.port = port
        self.token = None

    def call(self, method, path, body=None, expected=(200,), headers=None):
        payload = None
        request_headers = {"Accept": "application/json"}
        if headers:
            request_headers.update(headers)
        if self.token:
            request_headers["Authorization"] = "Bearer " + self.token
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            request_headers["Content-Type"] = "application/json; charset=utf-8"

        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body=payload, headers=request_headers)
            response = connection.getresponse()
            text = response.read().decode("utf-8", "replace")
            status = response.status
        finally:
            connection.close()

        if status not in expected:
            raise HttpFailure(method, path, status, text)
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    def login(self, username, password):
        data = self.call("POST", M6 + "/login", {"username": username, "password": password})
        self.token = data["access_token"]
        return self.token


class Runner:
    def __init__(self):
        self.steps = []

    def add(self, title, handler):
        self.steps.append((title, handler))

    def run(self):
        total = len(self.steps)
        started_all = time.time()
        for index, (title, handler) in enumerate(self.steps, 1):
            started = time.time()
            print(f"[{index}/{total}] {title} ... ", end="", flush=True)
            try:
                detail = handler()
            except HttpFailure as exc:
                print("FAILED")
                print(f"    请求: {exc.method} {exc.path}")
                print(f"    响应: HTTP {exc.status} {exc.body[:800]}")
                print(f"    失败步骤: 第 {index} 步 / 共 {total} 步 —— {title}")
                return 1
            except Exception as exc:  # noqa: BLE001 - 演示脚本要打印一切失败原因
                print("FAILED")
                print(f"    异常: {exc}")
                print(f"    失败步骤: 第 {index} 步 / 共 {total} 步 —— {title}")
                return 1
            elapsed = time.time() - started
            suffix = f"  {detail}" if detail else ""
            print(f"ok ({elapsed:.2f}s){suffix}")
        print(f"\n全部通过，总耗时 {time.time() - started_all:.2f}s。")
        return 0


def expect(condition, message):
    if not condition:
        raise RuntimeError(message)


def fmt(value):
    return json.dumps(value, ensure_ascii=False)


def main():
    parser = argparse.ArgumentParser(description="高校学生成长平台端到端演示")
    parser.add_argument("port", nargs="?", type=int, default=8090, help="服务端口，默认 8090")
    parser.add_argument("--password", default=os.environ.get("PLATFORM_ADMIN_PASSWORD", "AdminPassword123!"),
                        help="管理员密码，默认读 PLATFORM_ADMIN_PASSWORD")
    parser.add_argument("--term", default="2026-fall", help="指标/画像学期，默认 2026-fall")
    parser.add_argument("--skip-career", action="store_true", help="跳过 M5 职业推荐")
    parser.add_argument("--skip-m6", action="store_true", help="跳过 M6 数据服务链路")
    args = parser.parse_args()

    port = args.port
    term = args.term
    admin = Client(port)
    context = {"port": port, "term": term, "admin": admin}
    runner = Runner()

    # ---------------------------------------------------------------- 0. 健康检查
    def health():
        modules = admin.call("GET", MODULES)
        expect(isinstance(modules, list) and len(modules) == 6,
               f"模块数量应为 6，实际为 {len(modules) if isinstance(modules, list) else modules}")
        status = admin.call("GET", "/api/health")
        expect(status and status.get("status") == "ok", f"健康检查失败：{fmt(status)}")
        return f"6 个模块，health=ok"

    runner.add("检查服务与模块目录", health)

    # ---------------------------------------------------------------- M6 登录
    def login():
        admin.login("admin", args.password)
        me = admin.call("GET", M6 + "/me")
        expect(me.get("username") == "admin", f"登录身份异常：{fmt(me)}")
        return f"admin / {me.get('role')}"

    runner.add("登录管理员（M6 身份）", login)

    def login_demo_user(username, role, **identity):
        users = admin.call("GET", M6 + "/users")
        if not any(user["username"] == username for user in users):
            admin.call("POST", M6 + "/users", {
                "username": username, "password": USER_PASSWORD, "role": role, **identity,
            }, expected=(201,))
        client = Client(port)
        client.login(username, USER_PASSWORD)
        return client

    # ---------------------------------------------------------------- M1
    def import_batch(label, kind, mappings, rules, records, expected_failures=0):
        name = f"汇报样例·{label}"
        source = next((item for item in admin.call("GET", M1 + "/sources")
                       if item["name"] == name), None)
        if source is None:
            source = admin.call("POST", M1 + "/sources", {
                "name": name, "kind": kind, "access_mode": "file",
                "owner": "课程演示", "description": "虚构数据",
            }, expected=(201,))
        admin.call("PUT", f"{M1}/sources/{source['id']}/mappings", [
            {"source_field": raw, "standard_field": standard, "transform_expr": transform}
            for raw, standard, transform in mappings
        ])
        task = next((item for item in admin.call("GET", M1 + "/tasks")
                     if item["data_source_id"] == source["id"] and item["name"] == name), None)
        if task is None:
            task = admin.call("POST", M1 + "/tasks", {
                "data_source_id": source["id"], "name": name,
                "import_mode": "manual", "validation_rules": rules,
            }, expected=(201,))
        run = admin.call("POST", f"{M1}/tasks/{task['id']}/run", {
            "records": records, "idempotency_key": "presentation-v1",
        })["run"]
        expect(run["success_count"] == len(records) - expected_failures and
               run["failure_count"] == expected_failures, f"批次结果异常：{fmt(run)}")
        return f"批次 {run['id']}，{run['success_count']} 条成功、{run['failure_count']} 条失败"

    runner.add("M1 导入教务成绩并校验异常分数", lambda: import_batch(
        "教务成绩", "academic", [("xh", "student_id", "trim"), ("cj", "score", "number")],
        {"required": ["student_id", "score"], "ranges": {"score": {"min": 0, "max": 100}}},
        RECORDS, expected_failures=1))
    runner.add("M1 导入科研记录", lambda: import_batch(
        "科研活动", "research", [("research_no", "student_id", "trim")],
        {"required": ["student_id"]}, [{"research_no": STUDENT, "project": "校园数据分析课题"}]))
    runner.add("M1 导入实践记录", lambda: import_batch(
        "实践活动", "practice", [("practice_no", "student_id", "trim")],
        {"required": ["student_id"]}, [{"practice_no": STUDENT, "activity": "校园应用开发实践", "hours": 24}]))

    # ---------------------------------------------------------------- M2
    def merge_master():
        for student_id, name, major, class_name, org in STUDENTS:
            merged = admin.call("POST", M2 + "/student-master/merge", {
                "student_id": student_id, "student_no": student_id, "name": name,
                "major": major, "class_name": class_name, "org_id": org, "source": "presentation-v1",
            })
            expect(merged.get("synced_to_profile") is True, f"主数据没有同步到 M3：{fmt(merged)}")
        return "3 名学生已同步到画像模块"

    runner.add("M2 归并学生主数据", merge_master)

    def recalculate():
        result = admin.call("POST", M2 + "/recalculate", {
            "term": term,
            "student_ids": [student[0] for student in STUDENTS],
        })
        metrics = {row["student_id"]: row["metrics"] for row in result["results"]}
        expect(result["metric_count"] == 18 and metrics[STUDENT]["score_avg"] == 90 and
               metrics[STUDENT]["attendance_rate"] == 95 and metrics[AT_RISK]["score_avg"] == 51 and
               metrics[AT_RISK]["failed_courses"] == 2, f"指标结果异常：{fmt(metrics)}")
        return f"任务 {result['task_id']}，{result['metric_count']} 个指标"

    runner.add("M2 按指标口径重算", recalculate)

    # ---------------------------------------------------------------- M3
    def upsert_tag():
        admin.call("POST", M3 + "/tags", {
            "code": "e2e_score_good",
            "name": "成绩良好",
            "dimension": "学业",
            "description": "平均成绩不低于 85",
            "rule": {"metric": "score_avg", "operator": ">=", "value": 85},
        }, expected=(201,))
        return "e2e_score_good（score_avg ≥ 85）"

    runner.add("M3 维护画像标签", upsert_tag)

    def batch_profile():
        result = admin.call("POST", M3 + "/recalculate/batch", {"term": term})
        expect(result["count"] >= 3, f"批量重算学生数应 ≥ 3，实际 {result['count']}")
        return f"学期 {term}，{result['count']} 名学生"

    runner.add("M3 批量生成画像/标签/快照", batch_profile)

    def read_profile():
        profile = admin.call("GET", f"{M3}/students/{STUDENT}?term={term}")
        metrics = profile.get("metrics") or []
        tags = [tag.get("code") for tag in (profile.get("tags") or [])]
        expect(len(metrics) == 6 and "e2e_score_good" in tags and profile.get("snapshot"),
               f"{STUDENT} 画像缺少指标、标签或快照")
        return f"{STUDENT} 指标 {len(metrics)} 项，标签「成绩良好」"

    runner.add("M3 查询画像（指标/标签/快照）", read_profile)

    # ---------------------------------------------------------------- M4
    def generate_alerts():
        result = admin.call("POST", M4 + "/alerts/generate")
        expect(result["total_alerts"] > 0, f"没有生成任何预警：{fmt(result)}")
        return f"新生成 {result['generated']}，跳过 {result['skipped']}，共 {result['total_alerts']} 条"

    runner.add("M4 按规则生成预警", generate_alerts)

    def handle_alert():
        alerts = admin.call("GET", M4 + "/alerts")["alerts"]
        own = [alert for alert in alerts if alert["student_id"] == AT_RISK]
        closed = next((alert for alert in own if alert["status"] == "closed"), None)
        if closed:
            history = admin.call("GET", f"{M4}/alerts/{closed['id']}/interventions")
            if len(history["records"]) >= 2:
                return f"复用已处置预警 {closed['id']}（干预记录 {len(history['records'])} 条）"
        opened = next((alert for alert in own if alert["status"] == "open"), None)
        expect(opened is not None, f"{AT_RISK} 没有待处理预警")
        alert_id = opened["id"]
        claimed = admin.call("POST", f"{M4}/alerts/{alert_id}/claim", {"assignee": "王老师"})
        expect(claimed["status"] == "claimed", f"认领失败：{fmt(claimed)}")
        closed = admin.call("POST", f"{M4}/alerts/{alert_id}/handle", {
            "action": "close",
            "measures": "每周两次答疑，安排补考",
            "note": "端到端演示",
            "by": "王老师",
        })
        expect(closed["status"] == "closed", f"关闭失败：{fmt(closed)}")
        history = admin.call("GET", f"{M4}/alerts/{alert_id}/interventions")
        expect(len(history["records"]) >= 2, "认领+关闭应留下至少 2 条干预记录")
        return f"预警 {alert_id} 认领并关闭，干预记录 {len(history['records'])} 条"

    runner.add("M4 认领并处置预警", handle_alert)

    def dashboard():
        data = admin.call("GET", M4 + "/dashboard")
        expect(data["student_count"] >= 3, f"看板学生数异常：{fmt(data)}")
        return f"学生 {data['student_count']}，活跃预警 {data['active_alerts']}，超时 {data['overdue_alerts']}"

    runner.add("M4 学业看板", dashboard)

    def ready_alert():
        alerts = admin.call("GET", M4 + "/alerts?status=open")["alerts"]
        opened = next((alert for alert in alerts if alert["student_id"] == AT_RISK), None)
        expect(opened is not None, f"{AT_RISK} 没有可供现场认领的预警")
        return f"{AT_RISK} 的预警 #{opened['id']} 待处理"

    runner.add("M4 保留现场预警", ready_alert)

    # ---------------------------------------------------------------- M5
    if not args.skip_career:
        def career_flow():
            mode = admin.call("GET", M5 + "/mode")
            expect(mode.get("demo") is False, "画像联动需要 PLATFORM_CAREER_DEMO=0")
            center = login_demo_user(CAREER_CENTER, "career_center")
            student = login_demo_user(CAREER_STUDENT, "student", student_no=STUDENT,
                                      org_id=APPLICANT_ORG, class_id=STUDENTS[0][3])
            job = next((job for job in center.call("GET", M5 + "/jobs")
                        if job["title"] == CAREER_JOB), None)
            if job is None:
                job = center.call("POST", M5 + "/jobs", {
                    "title": CAREER_JOB, "industry": "信息技术", "job_type": "internship",
                    "description": "用学生画像中的平均成绩和出勤率演示岗位匹配。",
                    "requirements": [
                        {"competency_code": "score_avg", "threshold": 85, "weight": 3},
                        {"competency_code": "attendance_rate", "threshold": 90, "weight": 1},
                    ],
                }, expected=(201,))
            if job["status"] != "published":
                center.call("PUT", f"{M5}/jobs/{job['id']}/status", {"status": "published"})
            strategy = {
                "algorithm": "pass_and_proximity",
                "min_score": 70,
                "pass_weight": 60,
                "proximity_weight": 40,
                "allowed_industries": ["信息技术"],
                "allowed_job_types": ["internship"],
            }
            previous = center.call("GET", M5 + "/strategy", expected=(200, 409))
            if any(previous.get(key) != value for key, value in strategy.items()):
                center.call("PUT", M5 + "/strategy", strategy)
            items = student.call("POST", M5 + "/recommendations/query", {"term": term})["items"]
            item = next((item for item in items if item["job_id"] == job["id"]), None)
            expect(item is not None, f"{STUDENT} 没有匹配到演示岗位")
            path = f"{M5}/recommendations/{item['id']}"
            reason = student.call("GET", path + "/reason")
            scores = {criterion["competency_code"]: criterion["student_score"]
                      for criterion in reason["criteria"]}
            expect(scores == {"score_avg": 90, "attendance_rate": 95} and reason["score"] == 100,
                   f"岗位依据未使用预期的画像值：{fmt(reason)}")
            feedback = student.call("PUT", path + "/feedback", {
                "choice": "interested", "reason": "端到端演示：方向匹配",
            })
            expect(feedback.get("choice") == "interested", f"反馈保存失败：{fmt(feedback)}")
            return f"{STUDENT} 画像均分 90、出勤率 95，岗位匹配分 100，已验证反馈"

        runner.add("M5 推荐岗位 + 理由 + 反馈", career_flow)

    # ---------------------------------------------------------------- M6
    if not args.skip_m6:
        def ensure_users():
            context["applicant"] = login_demo_user(APPLICANT, "college_admin", org_id=APPLICANT_ORG)
            context["approver"] = login_demo_user(APPROVER, "data_admin")
            return "院系管理员申请，数据管理员发布和审批"

        runner.add("M6 准备数据管理员账号", ensure_users)

        def ensure_service():
            publisher = context["approver"]
            for service in publisher.call("GET", M6 + "/services"):
                if service["name"] == SERVICE_NAME and service["version"] == SERVICE_VERSION:
                    context["service_id"] = service["id"]
                    return f"复用服务 {service['id']}"
            service = publisher.call("POST", M6 + "/services", {
                "name": SERVICE_NAME,
                "provider_id": "student_profile",
                "version": SERVICE_VERSION,
                "fields": ["student_id", "name", "major", "class_name", "org_id"],
                "scope": {"type": "all"},
                "rate_per_minute": 60,
            }, expected=(201,))
            context["service_id"] = service["id"]
            return f"发布服务 {service['id']}（provider=student_profile）"

        runner.add("M6 发布数据服务", ensure_service)

        def apply(purpose):
            return context["applicant"].call("POST", M6 + "/applications", {
                "service_id": context["service_id"],
                "purpose": purpose,
                "scope": {"type": "college", "org_id": APPLICANT_ORG},
                "validity_seconds": 3600,
                "quota": 100,
                "rate_per_minute": 30,
            }, expected=(201,))

        def apply_and_approve():
            application = apply("端到端验证：读取学生画像基础数据")
            context["application_id"] = application["id"]
            grant = context["approver"].call(
                "POST", f"{M6}/applications/{application['id']}/decision",
                {"decision": "approve", "mask_level": "standard",
                 "validity_seconds": 3600, "quota": 100, "rate_per_minute": 30})
            context["grant_id"] = grant["grant_id"]
            return f"申请 {application['id']} 已批准，grant={grant['grant_id']}"

        runner.add("M6 申请授权并批准", apply_and_approve)

        def issue_and_invoke():
            applicant = context["applicant"]
            token = applicant.call(
                "POST", f"{M6}/applications/{context['application_id']}/token")["access_token"]
            expect(token.startswith("svc_"), "服务令牌格式异常")

            service_client = Client(port)
            service_client.token = token
            result = service_client.call(
                "POST", f"{M6}/services/{context['service_id']}/invoke",
                {"parameters": {"student_id": STUDENT}})
            records = result.get("records") or []
            expect(len(records) == 1, f"应返回 1 条学生记录，实际 {len(records)}：{fmt(result)[:400]}")
            expect(records[0].get("student_id") == STUDENT,
                   f"返回的学生不是 {STUDENT}：{fmt(records[0])[:300]}")
            outside = service_client.call(
                "POST", f"{M6}/services/{context['service_id']}/invoke",
                {"parameters": {"student_id": OUTSIDE}})
            expect(outside.get("records") == [], f"跨院查询返回了记录：{fmt(outside)}")

            applicant.call("POST", f"{M6}/applications/{context['application_id']}/revoke")
            revoked = service_client.call(
                "POST", f"{M6}/services/{context['service_id']}/invoke",
                {"parameters": {"student_id": STUDENT}}, expected=(401,))
            expect(isinstance(revoked, dict) and revoked.get("error"), "撤销后调用应被拒绝")
            return f"本院 {STUDENT} 返回 1 条，跨院 {OUTSIDE} 返回 0 条，撤销后返回 401"

        runner.add("M6 签发令牌、调用服务、撤销授权", issue_and_invoke)

        def ready_application():
            rows = context["applicant"].call("GET", M6 + "/applications")
            pending = next((row for row in rows if row["purpose"] == PENDING_PURPOSE and
                            row["service_id"] == context["service_id"] and row["status"] == "pending"), None)
            if pending is None:
                pending = apply(PENDING_PURPOSE)
            return f"申请 {pending['id']} 待审批"

        runner.add("M6 保留现场审批申请", ready_application)

    code = runner.run()
    if code == 0:
        base = f"http://127.0.0.1:{port}"
        print("\n演示入口：")
        print(f"  工作台: {base}/workspace")
        print(f"  画像:   {base}/workspace#profile")
        print(f"  预警:   {base}/workspace#alerts")
        if not args.skip_career:
            print(f"  职业推荐: {base}/career，学生账号 {CAREER_STUDENT}，岗位管理账号 {CAREER_CENTER}")
        if not args.skip_m6:
            print(f"  数据服务: {base}/data-services，审批账号 {APPROVER}，申请账号 {APPLICANT}")
        print(f"  课程数据: 学期 {term}，学生 {STUDENT}/{AT_RISK}/{OUTSIDE}")
    return code


if __name__ == "__main__":
    sys.exit(main())
