"""A stand-in for the provider's SIP and Voice v1 resources, kept in memory."""

import re

import httpx

from .common import ACCOUNT_SID, json_response, sid

ID = "[A-Z]{2}[0-9a-f]{32}"
# collection path: (the list's member, the SID's prefix)
COLLECTIONS = {
    "v1/IpRecords": ("ip_records", "IL"),
    "v1/SourceIpMappings": ("source_ip_mappings", "IB"),
    "v1/ConnectionPolicies": ("connection_policies", "NY"),
    "v1/ConnectionPolicies/*/Targets": ("targets", "NE"),
    "v1/ByocTrunks": ("byoc_trunks", "BY"),
    "SIP/Domains": ("domains", "SD"),
    "SIP/Domains/*/CredentialListMappings": ("credential_list_mappings", ""),
    "SIP/Domains/*/IpAccessControlListMappings": (
        "ip_access_control_list_mappings",
        "",
    ),
    "SIP/Domains/*/Auth/Registrations/CredentialListMappings": ("contents", ""),
    "SIP/Domains/*/Auth/Calls/CredentialListMappings": ("contents", ""),
    "SIP/Domains/*/Auth/Calls/IpAccessControlListMappings": ("contents", ""),
    "SIP/IpAccessControlLists": ("ip_access_control_lists", "AL"),
    "SIP/IpAccessControlLists/*/IpAddresses": ("ip_addresses", "IP"),
    "SIP/CredentialLists": ("credential_lists", "CL"),
    "SIP/CredentialLists/*/Credentials": ("credentials", "CR"),
}


class FakeSip:
    """Collections of resources by path; a parent's own are under its path."""

    @staticmethod
    def _code(number):
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        chars = []
        for _digit in range(8):
            chars.append(alphabet[number % len(alphabet)])
            number //= len(alphabet)
        return "".join(chars[:4]) + "-" + "".join(chars[4:])

    def __init__(self, page_size=2):
        self.page_size = page_size
        self.count = 0
        self.registrations = []
        self.hosts = set()  # {(a v1 resource, the host it was asked of)}
        self.recording = {}  # {domain path: setting}
        self.items = {}  # {collection path: {sid: resource}}
        self.sent = []  # (method, path, form) of everything but a GET
        self.refusals = {}  # {(method, path): (status, body)}

    def add(self, path, **values):
        """A resource made elsewhere, such as in the provider's console."""
        kind, prefix = self._collection(path)
        self.count += 1
        item = {"sid": sid(prefix, self.count), "account_sid": ACCOUNT_SID, **values}
        self.items.setdefault(path, {})[item["sid"]] = item
        return item

    def refuse(self, method, path, message="no", status=400, code=21231):
        body = {"message": message, "code": code, "status": status}
        self.refusals[method, path] = (status, body)

    @staticmethod
    def _collection(path):
        for pattern, kind in COLLECTIONS.items():
            if re.fullmatch(pattern.replace("*", ID), path):
                return kind
        return None

    @staticmethod
    def _form(request):
        values = {}
        for key, value in httpx.QueryParams(request.content.decode()).items():
            name = re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()
            values[name] = {"true": True, "false": False}.get(value, value)
        return values

    def __call__(self, request):
        self.hosts.add((request.url.path.startswith("/v1/"), request.url.host))
        path = request.url.path.split(f"/Accounts/{ACCOUNT_SID}/", 1)[-1]
        path = path.removesuffix(".json").strip("/")
        form = self._form(request) if request.method == "POST" else {}
        if request.method != "GET":
            self.sent.append((request.method, path, form))
        if (request.method, path) in self.refusals:
            status, body = self.refusals[request.method, path]
            return json_response(body, status)
        if path == "SIP/Registrations":
            return json_response({"registrations": self.registrations})
        if path.endswith("/ProvisionCodes") and request.method == "POST":
            parent, _slash, _key = path.rpartition("/")
            collection, _slash, credential_sid = parent.rpartition("/")
            if credential_sid not in self.items.get(collection, {}):
                return json_response({"message": "not found", "code": 20404}, 404)
            self.count += 1
            return json_response(
                {
                    "sid": sid("PG", self.count),
                    "code": self._code(self.count),
                    "expires_at": "2027-01-21T10:00:00Z",
                },
                201,
            )
        if self._collection(path):
            if request.method == "GET":
                return self._list(request, path)
            if path.endswith("Mappings"):  # it has the SID of the list it maps
                form = {"sid": next(iter(form.values()))}
                if form["sid"] in self.items.get(path, {}):
                    message = f"{form['sid']} already associated"
                    return json_response({"message": message, "code": 21231}, 400)
            item = self.add(path, **form)
            answer = {key: item[key] for key in item if key != "password"}
            return json_response(answer, 201)
        parent, _slash, key = path.rpartition("/")
        if key == "Recording":  # a setting of the domain, never created
            setting = self.recording.setdefault(
                parent, {"mode": "do-not-record", "trim": "do-not-trim"}
            )
            setting.update(form)
            return json_response(setting)
        item = self.items.get(parent, {}).get(key)
        if not item:
            return json_response({"message": "not found", "code": 20404}, 404)
        if request.method == "DELETE":
            del self.items[parent][key]
            for path in [p for p in self.items if p.startswith(f"{parent}/{key}/")]:
                del self.items[path]
            return httpx.Response(204)
        item.update(form)
        return json_response({key: item[key] for key in item if key != "password"})

    def _list(self, request, path):
        member = self._collection(path)[0]
        items = list(self.items.get(path, {}).values())
        page = int(request.url.params.get("Page", 0))
        rest = (page + 1) * self.page_size < len(items)
        part = items[page * self.page_size : (page + 1) * self.page_size]
        query = f"PageSize={self.page_size}&Page={page + 1}&PageToken=PA{page + 1}"
        if path.startswith("v1/"):
            url = f"https://voice.example.com/{path}?{query}" if rest else None
            return json_response({member: part, "meta": {"next_page_url": url}})
        url = f"/2010-04-01/Accounts/{ACCOUNT_SID}/{path}.json?{query}"
        return json_response({member: part, "next_page_uri": url if rest else None})
