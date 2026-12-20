"""Retry launching one Always Free Ampere instance until Oracle has capacity.
Prints nothing sensitive: logs of a public repo are visible to anyone."""
import os, sys, time, json, urllib.request, urllib.parse
import oci

E = os.environ
cfg = {
    "user": E["OCI_USER"], "tenancy": E["OCI_TENANCY"], "fingerprint": E["OCI_FINGERPRINT"],
    "key_content": E["OCI_KEY"], "region": E.get("OCI_REGION", "eu-stockholm-1"),
}
COMP = E["OCI_TENANCY"]
NAME = "Agente_Jose"
compute = net = ident = None

def tg(text):
    data = urllib.parse.urlencode({"chat_id": E["TG_CHAT_ID"], "text": text}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{E['TG_TOKEN']}/sendMessage", data, timeout=20)
    except Exception:
        print("telegram: failed")

def existing():
    for i in oci.pagination.list_call_get_all_results(compute.list_instances, COMP).data:
        if i.display_name == NAME and i.lifecycle_state not in ("TERMINATED", "TERMINATING"):
            return i
    return None

def public_ip(inst):
    for _ in range(30):
        vnics = compute.list_vnic_attachments(COMP, instance_id=inst.id).data
        if vnics:
            v = net.get_vnic(vnics[0].vnic_id).data
            if v.public_ip:
                return v.public_ip
        time.sleep(10)
    return "(todavía sin IP)"

def found(inst):
    ip = public_ip(inst)
    tg(f"🎉 Oracle: servidor {NAME} conseguido.\nIP pública: {ip}\nEl reintento automático se ha parado.")
    open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a").write("done=true\n")
    print("result: instance ready")

def main():
    global compute, net, ident
    compute = oci.core.ComputeClient(cfg)
    net = oci.core.VirtualNetworkClient(cfg)
    ident = oci.identity.IdentityClient(cfg)
    inst = existing()
    if inst:
        found(inst); sys.exit(0)

    subnets = [s for s in net.list_subnets(COMP).data if s.lifecycle_state == "AVAILABLE"]
    if not subnets:
        print("result: no subnet found"); tg("⚠️ Reintento Oracle: no encuentro la subred. Revisar."); sys.exit(1)
    ad = ident.list_availability_domains(COMP).data[0].name

    details = oci.core.models.LaunchInstanceDetails(
        availability_domain=ad, compartment_id=COMP, display_name=NAME,
        shape="VM.Standard.A1.Flex",
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(ocpus=1.0, memory_in_gbs=6.0),
        source_details=oci.core.models.InstanceSourceViaImageDetails(image_id=E["OCI_IMAGE"]),
        create_vnic_details=oci.core.models.CreateVnicDetails(subnet_id=subnets[0].id, assign_public_ip=True),
        metadata={"ssh_authorized_keys": E["SSH_PUBKEY"]},
    )

    deadline = time.time() + int(E.get("RUN_SECONDS", "0"))
    wait = 180
    n = 0
    while True:
        n += 1
        try:
            inst = compute.launch_instance(details).data
            print(f"try {n}: launched")
            found(inst); sys.exit(0)
        except oci.exceptions.ServiceError as e:
            if e.status == 429:
                print(f"try {n}: rate limited, slowing down"); wait = min(wait * 2, 900)
            elif "capacity" in (e.message or "").lower():
                print(f"try {n}: no capacity"); wait = 180
            else:
                print(f"try {n}: error {e.status}")
                if e.status in (400, 401, 403, 404):
                    tg(f"⚠️ Reintento Oracle parado: error {e.status} ({e.code}). Hay que revisar los Secrets o los permisos.")
                    open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a").write("done=true\n")
                    sys.exit(1)
        if time.time() + wait > deadline:
            break
        time.sleep(wait)
    print("result: no capacity this round")


try:
    main()
except SystemExit:
    raise
except Exception as e:
    print("result: unexpected error", type(e).__name__)
    sys.exit(1)
