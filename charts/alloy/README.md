# Alloy

EKS의 Pod 로그를 수집해 Loki로 전송합니다. Linux 노드의 `addon-alloy` namespace에
DaemonSet으로 배포하며, 수집 설정은 `values-template.yaml.j2`에서 관리합니다.

| 환경 | 배포 정의 | 수집 대상 | 전송 대상 |
| --- | --- | --- | --- |
| EKS | `addons/eks/alloy.yaml` | Pod 로그 | Loki |

## EKS 로그

`eks-demo`의 모든 노드에서 해당 노드의 Pod만 탐색하고, 읽기 전용으로 마운트한
`/var/log/pods`의 CRI 로그를 수집합니다. RBAC는 Pod의 get/list/watch만 허용합니다.
노드의 `/var/lib/alloy`에 읽기 위치를 보관해 Pod 재시작 후 이어서 수집합니다.

`eks-demo`는 `env/eks-demo.yaml`의 `alloy_network_policy`로 EKS Auto Mode의
`ApplicationNetworkPolicy`를 생성합니다. `workspaces` NodeClass의 `DefaultDeny`는
Sandbox뿐 아니라 Alloy에도 적용되므로 다음 통신을 명시적으로 허용합니다.

- 노드 서브넷 → Alloy TCP 12345: kubelet readiness 검사
- `addon-prometheus`의 Prometheus Pod → Alloy TCP 12345: `loki.write` metric 수집(ServiceMonitor `alloy`)
- Alloy → cluster DNS UDP/TCP 53, Kubernetes API Service TCP 443: Pod 탐색
- Alloy → `addon-loki`의 Loki Pod TCP 3100: 로그 전송(`loki.url`, cluster 안 Service)
- `addon-prometheus`의 Prometheus Pod → `eks-authenticator-logs` TCP 8888: 수집기 지표 수집(PodMonitor `eks-authenticator-logs`)

정책은 `addon-alloy`의 Alloy Pod만 선택합니다. 노드의 기본 차단과
`agent-forge-workspaces`의 격리 정책은 유지합니다. 노드 서브넷이나 Service CIDR을
변경하면 env의 허용 CIDR도 갱신합니다. 정책은 EKS Auto Mode의 Network Policy Controller와
`ApplicationNetworkPolicy` CRD가 필요합니다.
컨트롤러의 기본 차단·DNS 정책 동작은 [AWS 문서](https://docs.aws.amazon.com/eks/latest/userguide/auto-net-pol.html)를 따릅니다.

### 전송 실패와 재시도

`loki.write`는 5xx, 429, 연결 오류를 Loki가 응답할 때까지 재시도합니다(최대 30초 간격, 횟수 제한 없음). 대기열이 차면
파일 읽기가 멈추므로, 노드에 로그 파일이 남아 있는 동안 Loki 중단은 로그를 늦출 뿐 잃지 않습니다.
429를 제외한 4xx는 재시도하지 않고 batch를 버립니다(alloy v1.22.0 `shards.go`: "Only retry 429s, 500s and connection-level errors").

### 전송 지표와 경보

Prometheus가 Loki로 로그를 보내는 두 수집기의 지표를 수집합니다. Grafana의 addons 경보 두 개가 이 지표를 읽습니다
(`config/node-health-alerts.yaml`, 표는 `charts/grafana/README.md`).

| 수집기 | 수집 대상(job) | 유실 지표 | 전송 실패 지표 |
| --- | --- | --- | --- |
| DaemonSet `alloy` | ServiceMonitor `alloy` (`alloy`, 노드 이름은 `node` 라벨) | `loki_write_dropped_entries_total` 증가 | `loki_write_request_duration_seconds_count{status_code!~"2.."}` 증가. `status_code="-1"`은 HTTP 응답이 없는 연결 오류입니다. |
| Deployment `eks-authenticator-logs` | PodMonitor `eks-authenticator-logs` (`addon-alloy/eks-authenticator-logs`) | `otelcol_exporter_send_failed_log_records{exporter="otlp_http/loki"}` 증가 또는 새 시계열 | `otelcol_exporter_queue_size{exporter="otlp_http/loki"}` > 0 |

- `Logs dropped before reaching Loki`: 버린 로그는 Loki에 없고 다시 보내지 않습니다.
- `Log pushes to Loki failing`: 재시도 중이라 로그가 늦게 도착합니다.
- 수집기는 실패 카운터를 첫 실패 때 만듭니다. 그래서 경보는 새로 생긴 실패 시계열의 값을 5분 동안 유실로 셉니다.
- 수집기는 Loki 응답 429·502·503·504만 재시도하고 다른 오류 응답의 batch는 버립니다(collector v0.166.0 `otlphttpexporter`).
  대기열이 가득 차면 CloudWatch 읽기 위치를 앞으로 옮기지 않고 다음 조회에서 같은 페이지를 다시 읽습니다(`awscloudwatchreceiver`).

### Loki 주소 변경

Loki 주소나 경로를 바꿀 때는 두 번에 나누어 반영합니다. 이전 주소를 같은 변경에서 지우면, Alloy가 새 설정을 읽기 전까지
보내는 batch가 404 등 4xx로 버려집니다. 설정 재적재는 kubelet이 ConfigMap volume을 갱신한 뒤에 일어나며 1분 이상 걸릴 수 있습니다.

1. `loki.url`만 바꿔 동기화합니다.
2. 모든 Alloy Pod의 로그에 이전 주소로 보낸 `loki.write` 오류가 없고, 이전 주소에 들어오는 push가 없는지 확인합니다.
3. 다음 변경에서 이전 주소(route, Service 등)를 지웁니다.

로그에는 `cluster`, `namespace`, `pod`, `container`, `app`, `job` 라벨을 붙입니다.
Grafana의 Loki 데이터소스에서 다음 쿼리로 확인합니다.

```logql
{cluster="eks-demo", namespace="agent-studio"}
```

Argo Workflow Pod의 로그에는 `runway_workflow`와 `runway_step_task`를 붙입니다.
`runway_step_task`는 노드 이름의 마지막 작업 이름이며 재시도 번호와 행렬 인자는 제외합니다.
Pod가 삭제된 뒤에도 다음 쿼리에서 워크플로 이름을 지정해 해당 작업의 로그를 조회할 수 있습니다.

```logql
{namespace="app-delivery", runway_workflow="<workflow>", runway_step_task="build", container="main"}
```

## 적용과 확인

저장소 루트에서 실행합니다. 생성된 values는 직접 수정하지 않습니다.

```bash
./scripts/gen_values.py -p eks -r alloy
./scripts/validate.py -r alloy
```

Git에 반영하면 addons Application이 자동 동기화합니다.
로그 읽기 위치는 노드의 `/var/lib/alloy`에 유지됩니다.

```bash
kubectl --context eks-demo get application alloy-eks-demo -n argocd
kubectl --context eks-demo get daemonset,pods -n addon-alloy
kubectl --context eks-demo get applicationnetworkpolicies,policyendpoints -n addon-alloy
kubectl --context eks-demo logs -n addon-alloy daemonset/alloy -c alloy --tail=50
```

## EKS 관리형 CNI 로그

EKS Auto Mode의 network-policy-agent와 eBPF SDK는 호스트 프로세스다. Pod 로그 탐색으로 수집되지
않으므로 `/var/log/aws-routed-eni/`의 두 로그를 기존 읽기 전용 mount에서 수집한다. 오류·실패만
보존하고 `cluster`, `node`, `namespace`, `job`으로 조회한다. 대량 conntrack 정상 로그는 버린다.
`job="kube-system/aws-network-policy-agent"`의 `Failed to Attach Egress TC probe`를 Grafana가
5분 창으로 평가해 Keep으로 보낸다. Slack 메시지는 Keep이 보낸다(`charts/keep/README.md`).

`--disable-reporting`으로 외부 usage report를 중지한다. Loki 전송과 수집 상태 검사는 계속 동작한다.

## EKS 제어면 인증 로그

`eks-demo`의 관리형 제어면은 인증 로그를 CloudWatch Logs 그룹 `/aws/eks/eks-demo/cluster`에 씁니다.
`addon-alloy/eks-authenticator-logs` 수집기 한 개가 `authenticator-` 스트림만 읽어 Loki에 전송합니다.
CloudWatch 원본 보존 기간은 30일입니다. 최초 시작 시 직전 24시간을 가져오고 이후 1분마다 읽습니다.
수집 시점은 CloudWatch 기록 지연을 고려해 5분 늦춥니다. 재시작하면 같은 볼륨의 체크포인트와 전송 대기열에서 이어갑니다.
수집기는 자체 지표를 Pod의 TCP 8888로 제공하고, Prometheus가 PodMonitor `eks-authenticator-logs`로 수집합니다
(경보는 "전송 지표와 경보" 참고).

`terraform-env-demo`의 `demo/4-role`, `demo/5-eks` 순서로 전용 Pod Identity를 먼저 적용합니다.
수집기에는 이 로그 그룹의 `logs:FilterLogEvents` 권한이 필요합니다.
Grafana의 Loki 데이터 소스에서 다음 쿼리로 인증 로그를 찾습니다. `cluster`는 같은 EKS 클러스터의 Pod 로그에도 붙는 공통 레이블입니다.

```logql
{cluster="eks-demo", service_name="eks-authenticator"}
```

공통 레이블을 추가하기 전에 수집한 인증 로그까지 조회하려면 `{k8s_cluster_name="eks-demo", service_name="eks-authenticator"}`를 사용합니다. 기존 로그의 인덱스는 수집 당시의 레이블을 유지합니다.

## Azure Compute

`azure-compute`는 Azure의 Forge 데스크톱 VM과 Runway VMSS를 1분 간격으로 확인합니다. Forge 전용 리소스 그룹에서 `forge-desktop`·`forge-pool` 태그가 있는 VM과 Runway 전용 그룹에서 `opspresso-delivery-project`·`opspresso-delivery-env` 태그가 있는 VMSS만 읽습니다.

| 자료 | 수집과 조회 |
| --- | --- |
| 직렬 부팅 로그 | VM·VMSS 인스턴스의 managed boot diagnostics가 제공하는 직렬 콘솔 출력을 Loki의 `{job="azure-compute",source="boot-serial"}`에 전송합니다. 시각은 수집 시각입니다. 스크린샷은 열지 않습니다. |
| 플랫폼 지표 | Azure Monitor의 지표 정의를 조회하고 각 지표의 기본 집계로 리소스 전체 값을 요청합니다. 최근 15분에 관측값이 있는 지표의 최신 값과 Azure 시각을 Prometheus `azure_compute_platform_metric`으로 제공합니다. VMSS 지표는 세트 단위입니다. |
| 수집 상태 | `azure_compute_collection_success`, `azure_compute_collection_timestamp_seconds`, `azure_compute_owned_resources`로 실패·지연·대상 수를 확인합니다. 실패 로그에는 HTTP 상태 또는 오류 종류가 남습니다. |

`terraform-env-azure/dmz/8-compute-observability`에서 수집 권한을 적용한 후 `terraform output -json azure_compute` 결과를 `env/eks-demo.yaml`의 `azure_compute`에 넣으세요. `tenant_id`, `client_id`, `subscription_id`, `forge_group`, `runway_group`은 필수입니다. 기존 `alloy_network_policy.dns_cidrs`가 수집기의 DNS 통신에도 쓰입니다. 환경 설정이 없으면 수집기는 배포되지 않습니다.

`./scripts/gen_values.py -p eks -r alloy`로 values를 생성하고 Helm 검증 후 배포합니다. `addon-alloy/azure-compute`가 준비된 뒤 Prometheus에서 `azure_compute_collection_success == 1`을 확인하세요. 대상이 없으면 `azure_compute_owned_resources`가 0입니다. 값이 있으면 `owner`·`resource_group`·`resource`로 지표와 Loki 로그를 조회하세요. 403이면 두 Azure 역할 할당과 EKS issuer·ServiceAccount subject를 확인하세요.

수집기는 Loki가 수락한 뒤 해당 직렬 로그의 바이트 위치를 PVC에 기록합니다. 응답과 저장 사이에 중단되면 마지막 배치가 반복될 수 있습니다. VM이 수집 전에 삭제되면 Azure의 원본을 다시 읽을 수 없습니다. 수집 대상에 게스트 OS 전체 이벤트나 Azure 스크린샷은 포함되지 않습니다. 환경 설정을 제거하면 Argo CD가 전용 수집 리소스를 정리하므로 재수집을 피하려면 PVC 위치를 먼저 보관하세요.
