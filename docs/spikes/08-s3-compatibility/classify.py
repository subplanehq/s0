"""Sort every Ceph S3 test into an s0 scope group, from its markers and source only.

Written before any full run, so results cannot influence the groups.
usage: classify.py SUITE_DIR MARKS_JSON > classes.tsv   (MARKS_JSON comes from s0plug.py)
"""
import ast, json, pathlib, re, sys

suite = pathlib.Path(sys.argv[1]) / "s3tests" / "functional"
marks = json.load(open(sys.argv[2]))
ACL = re.compile(r"""\bACL\s*=|['"]ACL['"]|_acl\(|Grant(Read|Write|FullControl)|x-amz-acl|['"]acl['"]""")

src, calls = {}, {}
for path in suite.glob("*.py"):
    text = path.read_text()
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef):
            src[node.name] = "\n".join(l for l in ast.get_source_segment(text, node).splitlines()
                                       if not l.strip().startswith("#"))
            calls[node.name] = {n.func.id for n in ast.walk(node)
                                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}

def uses_acl(name, seen=()):
    if name in seen or name not in src:
        return False
    return bool(ACL.search(src[name])) or any(uses_acl(c, (*seen, name)) for c in calls[name])

def signs_v2_form(name, seen=()):
    """Browser POST tests in the suite sign with HMAC-SHA1, which is Signature V2."""
    if name in seen or name not in src:
        return False
    return "sha1" in src[name] or any(signs_v2_form(c, (*seen, name)) for c in calls[name])

def classify(nodeid, m):
    file, name = nodeid.split("/")[-1].split("::")
    name = name.split("[")[0]
    has = lambda *x: bool(m & set(x))
    if has("skip") or file == "test_utils.py": return "out", "not a server test"
    if has("fails_on_aws"): return "out", "suite says AWS itself fails it"
    if has("s3select"): return "out", "S3 Select (README: not in scope)"
    if any("bucket_logging" in x for x in m) or has("fails_without_logging_rollover"): return "out", "bucket access logging (not in README scope)"
    if has("cloud_transition", "cloud_restore", "target_by_bucket"): return "out", "Ceph cloud tiering"
    if has("s3website"): return "out", "static websites (not in README scope)"
    if has("sns", "s3control"): return "out", "SNS topic or S3 Control API"
    if has("auth_aws2") or re.search(r"(presigned\w*_v2$|_aws2)", name) or signs_v2_form(name): return "out", "Signature V2 (retired)"
    if has("iam_tenant") or "tenant" in name: return "out", "Ceph tenants"
    if re.search(r"usage|unordered|torrent|account_usage|bucket_head_extended|appendobject", name) or has("appendobject"): return "out", "Ceph extension"
    if has("webidentity_test") or any(x.startswith("token_") for x in m): return "later", "web identity (needs Keycloak, not run)"
    if has("lifecycle_transition", "storage_class"): return "choice", "storage classes and transitions"
    if file == "test_iam.py" or has("iam_account", "iam_user", "iam_role", "iam_cross_account", "abac_test", "session_policy", "role_policy", "group", "group_policy"): return "choice", "AWS IAM API"
    if has("object_ownership") or uses_acl(name): return "choice", "needs ACLs"
    if has("lifecycle_expiration"): return "required", "lifecycle expiry (needs a shortened day)"
    for mark, area in (("object_lock", "object lock"), ("test_of_sts", "temporary credentials"),
                       ("encryption", "encryption"), ("bucket_encryption", "encryption"), ("sse_s3", "encryption"),
                       ("lifecycle", "lifecycle rules"), ("conditional_write", "conditional writes"),
                       ("checksum", "checksums"), ("versioning", "versioning"), ("delete_marker", "versioning"),
                       ("bucket_policy", "bucket policy"), ("tagging", "tags")):
        if mark in m: return "required", area
    for pat, area in ((r"sse|encrypt|kms", "encryption"), (r"object_lock|retention|legal_hold", "object lock"),
                      (r"checksum|object_attributes", "checksums"), (r"version", "versioning"),
                      (r"if(none?)?match|if(un)?modified|conditional", "conditional requests"),
                      (r"policy|public_block|block_public", "bucket policy"), (r"post_object|post_action", "browser POST uploads"),
                      (r"cors", "CORS"), (r"multipart|upload_part", "multipart"), (r"bucket_list|listv2|list_objects", "listing"),
                      (r"copy", "copy"), (r"range", "range reads"), (r"atomic", "atomic writes"),
                      (r"raw|presigned|x_amz_expires", "presigned URLs"), (r"tag", "tags")):
        if re.search(pat, name): return "required", area
    if file == "test_headers.py": return "required", "request signing and headers"
    if "bucket" in name: return "required", "buckets"
    return "required", "objects"

print("scope\tarea\ttest")
for nodeid, m in sorted(marks.items()):
    print(*classify(nodeid, set(m)), nodeid.split("/")[-1], sep="\t")
