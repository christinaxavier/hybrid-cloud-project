"""Optional Kubernetes runtime: single-node K3s inside the private VM."""
from __future__ import annotations

from .remote import IMAGE, ROOT, Host, log


def manifest(tag: str, provider: str) -> str:
    text = (ROOT / "infra" / "k8s" / "cirrus.yaml").read_text()
    return text.replace("__TAG__", tag).replace("__PROVIDER__", provider)


def deploy(host: Host, tag: str, provider: str) -> None:
    log("Deploying to K3s (the first run installs it)")
    host.run(f"""set -e
if ! command -v k3s >/dev/null; then
  curl -sfL https://get.k3s.io -o /tmp/k3s-install.sh
  sudo INSTALL_K3S_EXEC="--disable traefik --disable servicelb --disable metrics-server" sh /tmp/k3s-install.sh </dev/null
fi
sudo systemctl enable --now k3s
sudo docker rm -f cirrus-app >/dev/null 2>&1 || true   # frees port 80
sudo docker save {IMAGE}:{tag} | sudo k3s ctr images import -
for i in $(seq 60); do sudo k3s kubectl get nodes 2>/dev/null | grep -q ' Ready' && break; sleep 2; done
sudo k3s kubectl apply -f - <<'MANIFEST'
{manifest(tag, provider)}
MANIFEST
sudo k3s kubectl rollout status deployment/cirrus-app --timeout=180s
sudo k3s kubectl get pods -o wide
""")


def stop(host: Host) -> None:
    """Remove the K3s copy so that plain Docker can use port 80."""
    host.run("""set -e
if command -v k3s >/dev/null && systemctl is-enabled -q k3s; then
  for i in $(seq 30); do sudo k3s kubectl get nodes >/dev/null 2>&1 && break; sleep 2; done
  sudo k3s kubectl delete deployment cirrus-app --ignore-not-found --wait=true
  sudo systemctl disable k3s
fi
# Stopping the service leaves its containers running; this ends them as well.
if command -v k3s-killall.sh >/dev/null; then sudo k3s-killall.sh >/dev/null 2>&1; fi
""")
