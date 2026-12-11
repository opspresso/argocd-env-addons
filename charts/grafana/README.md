# grafana

## 로그인

플랫폼 Dex(`https://sso.demo.opsp.dev`, `charts/dex`)로 로그인한다. 다른 addon과 같은 Dex이며 client는 `charts/dex`의 `grafana-sso`다.

- 로그인 화면은 바로 Dex로 이동한다(`auto_login`). 아이디·비밀번호 폼은 숨긴다(`disable_login_form`).
- `sso.admin_groups`는 Grafana `Admin`, 그 밖의 사용자는 `Viewer`를 받는다. 로그인할 때마다 다시 맞춘다.
- 이미 있는 사용자는 같은 이메일로 연결된다(`oauth_allow_insecure_email_lookup`).
- 로컬 관리자(`/k8s/common/admin-user`, `admin-password`)와 LLDAP 관리자는 login `admin`이 같다. 둘의 email을
  `lldap.admin_email`로 맞춰 같은 계정으로 연결한다(`security.admin_email`, `charts/lldap/README.md`).

## Secrets Manager 시크릿

`install/eks/secrets.sh`가 없을 때만 만든다.

| 시크릿 | 읽는 곳 |
| --- | --- |
| `/k8s/common/admin-user`, `admin-password` | `grafana-secret`(로컬 관리자) |
| `/k8s/common/grafana/oidc-client-secret` | `grafana-secret`, `dex-secret`(Dex client `grafana-sso`) |
| `/k8s/common/keep/grafana-api-key` | `grafana-secret`(Keep contact point) |

Dex는 시작할 때만 client secret을 읽는다. secret을 바꾸면 `dex-secret`이 갱신된 뒤
`kubectl -n addon-dex rollout restart deploy/dex`를 실행한다.

## 대시보드

Grafana 홈은 **System Overview**다. 문제를 찾을 때는 아래 표의 위쪽 대시보드에서 아래쪽 대시보드로 내려간다.

| 대시보드 (uid) | 질문 | 주요 내용 |
| --- | --- | --- |
| System Overview (`cluster-overview`) | 지금 무엇이 잘못됐고 여유는 얼마나 남았나 | 시스템 상태, golden signal, 용량, namespace·수집 job 가용성, 문제 목록, 노드·ingress 표, 추이 |
| Service Status (`service-status`) | 배포된 서비스가 각각 정상인가 | namespace별 workload 표, ingress 트래픽·오류·지연, 자원, 오류 로그 |
| Kubernetes Cluster (`kube-cluster`) | 클러스터와 어느 노드가 왜 불안정한가 | 노드 상태, 예약·사용 용량, 노드 fleet 표·구성, API server·etcd, 호스트 압박, Loki 로그 전송, 노드 저장소·네트워크 |
| Kubernetes Workload (`kube-workload`) | 이 workload의 어느 Pod·컨테이너가 문제인가 | 상태 타일, workload·Pod 목록, 문제·종료 사유, 컨테이너 자원, 서비스 트래픽, PVC, 로그 |
| Workspace Capacity (`workspace-capacity`) | Agent workspace 용량이 남아 있나 | workspace quota, sandbox 자원, Forge·Knowledge 가용성 |
| ArgoCD, Istio Mesh, Istio Control Plane | upstream 제공 대시보드 | Argo CD 동기화, mesh 요약, istiod |

### System Overview

- `System status`는 차단 문제의 합계다: NotReady 노드, degraded workload, 준비되지 않은 Pod, 비정상 Argo CD 앱,
  firing 중인 critical Prometheus 경보. 0이면 `ALL SYSTEMS OPERATIONAL`이다. warning 경보는 세지 않고 `Firing alerts`와 경보 목록에 나온다.
- 문제 타일은 정상일 때 0이고 초록색이다. 정보용 값(노드 수, 활성 Pod, 24시간 노드 생성, 재시작)은 파란색이다.
- `Golden signals` 줄은 ingress 요청량·성공률·p95 지연과 Kubernetes API 성공률·p99 지연, 수집 target 응답률이다.
  성공률의 실패 정의는 아래 공통 규칙과 같다.
- `CPU requested`·`Memory requested`는 Pending·Running Pod의 requests만 합한다. EKS Auto Mode는 스케줄할 수 없는 Pod가
  생기면 노드를 추가하므로 높은 예약률 자체는 문제가 아니다. 스케줄할 수 없는 Pod가 문제 신호다.
- `Namespace availability`는 namespace마다 workload의 available/desired 중 가장 낮은 값이다. 타일을 누르면 `service-status`가 열린다.
  `Monitoring targets`는 scrape job별 응답 target 비율이다. Auto Mode의 노드 교체 중에는 node 단위 job이 잠시 100% 아래로 내려간다.
- 문제 표(경보, degraded workload, 준비되지 않은 Pod, Argo CD 앱)는 문제가 없으면 빈 상태 문구를 보여준다.

### Kubernetes Cluster

- `Node pool` 변수는 노드 상태 타일, `Nodes` 표, 노드 구성 패널을 Karpenter node pool로 거른다. `Host` 변수는 호스트 패널을 거른다.
- `Nodes` 표는 노드마다 pool·instance type·capacity type·zone, Ready·cordon 상태, 나이, 호스트 CPU·메모리·디스크 사용률과
  CPU·메모리 requests 비율, Pod 수를 보여준다.
- `Control plane` 줄은 API server가 보고한 요청 code·verb별 p99 지연·etcd 요청 지연이다. EKS는 etcd를 직접 노출하지 않는다.
- `Log Shipping to Loki`는 Alloy와 EKS 인증 로그 수집기가 5분 동안 버린 로그 수, Alloy의 실패한 Loki push(HTTP 상태별, `-1`은
  응답 없음), 수집기 대기열의 batch 수를 보여준다. 정상이면 모두 0이다. 두 로그 경보가 이 패널로 연결된다.

### Kubernetes Workload

- `Workload inventory`는 선택한 범위의 workload마다 desired·available·Ready 비율·실행 중 Pod·1시간 재시작·CPU·메모리를 보여준다.
  Ready가 낮은 행이 위로 정렬된다. workload를 누르면 이 대시보드가 그 workload로 좁혀진다.
- `Pods` 표는 선택한 workload의 Pod마다 phase·Ready·재시작·나이·CPU·메모리·노드를 보여준다.
- `Error and warning lines`는 선택한 Pod의 Loki 로그 중 error·fatal·panic·exception·warn과 일치하는 줄이다(대소문자 무시).

### Service Status

- `Namespace` 변수는 여러 개를 고를 수 있고 기본값은 전체다.
- Workloads 표는 Deployment·StatefulSet·DaemonSet마다 한 행이다. `Availability`는 available/desired이고
  `CPU / request`는 사용량/requests 합계다. `Worst memory / limit`은 workload에서 limit 대비 사용률이 가장 높은 컨테이너다.
  limit이 없으면 N/A다. 가용성이 낮은 행이 위로 정렬된다.
- 트래픽 패널은 Istio ingress gateway가 보고한 값(`reporter="source"`)이다. 이 클러스터에서는 sidecar의 destination 보고가
  거의 없어서 upstream Istio Service·Workload 대시보드는 비어 있었다. 그래서 두 대시보드를 제거하고 이 화면으로 대체했다.
- 오류 로그는 Loki에서 `level=error|fatal|critical`, `ERROR`, `FATAL`, `CRITICAL`, `panic:`, `Exception`과 일치하는 줄이다.

### 공통 규칙

- 실패 요청은 5xx와 transport code `0`이다. 클라이언트가 먼저 연결을 끊은 요청(response flag `DC`)은 서버 실패가 아니므로 제외한다.
  대시보드와 경보가 같은 정의를 쓴다.
- 대시보드 임계값은 경보 임계값과 같다. 빨간 패널과 경보는 같은 상태를 뜻한다.
- 시계열의 빈 구간을 연결하지 않는다. `up=0`은 수집 실패이고 빈 구간은 데이터 없음이다.
- `kube-cluster`의 호스트 패널은 `instance`로 과거와 현재를 비교한다. 과거 node-exporter 지표에는 `node` 라벨이 없다.

## 경보

Grafana는 `config/*.yaml`의 규칙을 평가하고 모든 경보를 `keep` contact point(Keep webhook)로만 보낸다.
Slack 메시지는 Keep이 보낸다(`charts/keep/README.md`). API key는 `/k8s/common/keep/grafana-api-key`다.
Argo CD 앱의 degraded·sync 실패는 Argo CD notifications가 Keep으로 보내므로
Grafana 규칙으로 중복하지 않는다.

### 심각도와 알림 정책

| severity | 의미 |
| --- | --- |
| `critical` | 서비스 중단이나 데이터 손실이 진행 중이다. 바로 대응한다. |
| `warning` | 당일 안에 확인한다. 용량 감소·불안정 징후다. |

- 알림 정책은 `group_by: ['...']`로 경보마다 따로 보낸다. Keep은 알림 전체의 status를 각 경보에 적용하므로,
  firing과 resolved가 섞인 그룹은 resolved 경보도 firing으로 기록된다.
- contact point의 `title`은 규칙 이름(`alertname`)이다. Keep은 이 값을 경보 이름으로 쓴다.
- 반복 전송(4시간)은 Keep의 경보 상태만 갱신한다. Keep은 status가 바뀔 때만 Slack에 보낸다.

### 오류와 데이터 없음 처리

- Prometheus 쿼리가 실패하면 모든 규칙은 직전 상태를 유지한다(`execErrState: KeepLast`). 이전에는 오류 상태가
  모든 규칙을 Alerting으로 바꿔서, Prometheus가 재시작할 때 NotReady·PVC 95%·메모리 92% 경보가 동시에 거짓으로 발생했다.
- 쿼리 실패는 `Prometheus is not answering alert queries` 규칙 하나만 알린다. 이 규칙은 `vector(0)`을 평가하고
  쿼리가 3분 동안 실패하면 critical을 보낸다.
- 결과가 비면 정상이다(`noDataState: OK`). 수집 대상 자체가 사라지면 `Core monitoring job has no targets`가 알린다.
- Grafana 자체가 멈추면 Grafana 경보도 평가·전송할 수 없다. 외부 감시로 Grafana 도달성과 알림 heartbeat를 확인해야
  알림 경로 전체를 보장할 수 있다.

### 노드·수집 (`config/node-health-alerts.yaml`)

| 경보 | 조건 | 유지 | severity |
| --- | --- | --- | --- |
| Prometheus is not answering alert queries | Prometheus 쿼리 실패 | 3분 | critical |
| Kubernetes node is not Ready | Ready가 false/unknown. Auto Mode가 drain 중인 노드(`karpenter.sh/disrupted`)는 제외 | 2분 | critical |
| Node under memory or PID pressure | kubelet MemoryPressure/PIDPressure | 1분 | critical |
| Node under disk pressure | kubelet DiskPressure | 5분 | critical |
| Node filesystem above 85% / 95% used | 쓰기 가능한 `/`, `/local` | 10분 / 2분 | warning / critical |
| Host memory usage above 85% / 92% | 1 - MemAvailable/MemTotal | 5분 / 2분 | warning / critical |
| Kernel vmalloc above 20% of RAM | VmallocUsed / MemTotal | 15분 | warning |
| Kernel vmalloc growing steadily for 6 hours | 최근 2시간 구간 3개가 모두 64MiB 넘게 증가. 한 구간이라도 32MiB 미만이면 해소. 6시간 기록이 없는 노드는 제외 | 15분 | warning |
| Tasks stalled on memory above 10% | 메모리 PSI | 2분 | warning |
| Node CPU busy above 90% | 비유휴 CPU | 10분 | warning |
| Core monitoring target down | node-exporter·kubelet·apiserver·kube-state-metrics·Loki·Alloy·EKS 인증 로그 수집기 target의 `up=0` | 5분 | warning |
| Core monitoring job has no targets | 위 job이 discovery에서 사라짐 | 2분 | critical |
| Several containers restarting on one node | 한 노드에서 10분 안에 서로 다른 컨테이너 3개 이상 재시작 | 즉시 | warning |
| Liveness probes failing for several pods on one node | 한 kubelet에서 5분 안에 Pod 2개 이상 liveness 실패 | 즉시 | warning |
| Logs dropped before reaching Loki | Alloy·EKS 인증 로그 수집기가 5분 안에 로그를 버림. `job`·`reason`별 | 즉시 | critical |
| Log pushes to Loki failing | Alloy의 2xx가 아닌 Loki 요청 5분 rate >0, 또는 수집기 전송 대기열 >0. `job`·`status_code`별 | 10분 | warning |

vmalloc 증가 경보는 계속 늘어나는 누수만 잡는다. 볼륨이 있는 Pod가 노드에 한꺼번에 배치되면 vmalloc이 한 번에 수백 MiB
올라간 뒤 그대로 유지된다. 예전 규칙(6시간 전 대비 256MiB)은 이 계단을 누수로 보고 6시간 동안 경보를 유지했다.

Auto Mode는 하루 10대 안팎의 노드를 교체한다. 교체되는 노드의 target은 몇 분 동안 실패한 뒤 discovery에서 사라진다.
`Core monitoring target down`이 5분을 기다리는 이유다. 한 컨테이너의 반복 재시작은 노드 경보가 아니라
workload 경보(`Container stuck in CrashLoopBackOff`)로 보고한다.

### Workload (`config/workload-health-alerts.yaml`)

| 경보 | 조건 | 유지 | severity |
| --- | --- | --- | --- |
| Workload has no available replicas | desired >0이고 available=0 | 10분 | critical |
| Workload replicas below desired | 일부만 available | 10분 | warning |
| Service HTTP error rate above 5% | ingress 요청 >0.1 req/s 중 5xx·code 0(`DC` 제외) >5% | 5분 | critical |
| Container stuck in CrashLoopBackOff | 컨테이너(init·sidecar 포함)가 `CrashLoopBackOff`. 5분 창으로 재시작 사이의 짧은 실행을 메운다 | 10분 | critical |
| Workload container OOMKilled | 최근 10분 재시작의 마지막 종료 사유가 OOMKilled | 즉시 | critical |
| Workload container cannot start | ImagePullBackOff·CreateContainerConfigError 등 | 5분 | critical |
| Workload container memory above 90% of limit | 양수 memory limit 대비 working set | 5분 | warning |
| Pod failed recently | 최근 1시간 안에 Failed가 된 Pod. Job·Workflow Pod, 노드 종료로 멈춘 Pod 제외 | 5분 | warning |
| Job failed | 최근 1시간 안에 실패한 Job | 즉시 | warning |
| Pod unschedulable | 스케줄할 수 없는 Pod | 10분 | warning |
| PersistentVolume above 85% / 95% used | kubelet volume 통계 | 15분 / 2분 | warning / critical |
| Argo CD application Degraded | `argocd_app_info`의 health가 `Degraded` | 10분 | critical |
| Argo CD application sync status Unknown | `argocd_app_info`의 sync status가 `Unknown` | 15분 | critical |

- Keep은 `critical`만 Slack으로 보낸다(`charts/keep/README.md`). `warning`은 Keep에만 남는다.
  사람이 확인해야 하는 문제만 `critical`로 두고, 짧게 지나가는 상태는 `for`로 기다린다.
- Recreate 전략의 단일 replica workload(Grafana, Prometheus, Loki)는 배포할 때마다 잠시 중단되고, 처음 설치하는
  workload는 의존 서비스를 기다린다. 전체 중단 경보는 이 둘을 넘는 10분을 기다린다.
- 새 Pod가 의존 서비스를 기다리며 몇 번 재시작하는 것은 스스로 끝난다. 그래서 재시작 횟수가 아니라
  10분 넘게 이어지는 `CrashLoopBackOff`만 알린다.
- Argo CD 앱 경보는 앱이 삭제되면 series가 사라져 해소된다.
- `Pod failed recently`와 `Job failed`는 실패 후 1시간이 지나면 해소된다. 실패한 객체가 남아 있어도 12시간마다
  같은 경보를 반복하지 않게 하기 위해서다.
- `CPU/Memory requests above 90%` 경보는 제거했다. Auto Mode에서는 높은 예약률이 정상 운영 상태이고,
  실제 문제는 `Pod unschedulable`로 알린다. `Istio success rate below 99%`는 HTTP 오류율 경보와 같은 신호여서 합쳤다.
  `Container restarted after Error`는 반복 재시작 경보로 대체했다.

### 기타 규칙

- `config/cni-health-alerts.yaml`: Alloy가 수집한 Loki 로그에서 AWS network policy agent의 egress BPF attach 실패를 즉시 알린다(critical).
- `config/workspace-alerts.yaml`의 Prometheus 규칙은 Grafana를 거치지 않고 Alertmanager가 Keep으로 직접 보낸다.

### Prometheus 규칙과의 역할 분담

경보는 두 엔진에서 나온다. 한 증상은 한 엔진만 알린다. 그래야 Keep에 같은 문제가 이름이 다른 경보 두 개로 쌓이지 않는다.

| 엔진 | 맡는 증상 |
| --- | --- |
| Grafana (`config/*-alerts.yaml`) | 노드·workload 증상. 대시보드 링크와 첫 조치를 담고 promtool로 검사한다 |
| Prometheus (kube-prometheus-stack 기본 규칙) | Prometheus·Alertmanager·operator·kube-state-metrics 자체, API server SLO, 인증서, 예측형 디스크·PV 고갈, scrape target 실패 |
| Prometheus (`charts/prometheus-stack/values.yaml`) | `NodePoolNearLimit`: NodePool의 노드 CPU·메모리 capacity나 노드 수가 `spec.limits`의 90%를 15분 넘김(warning) |

- 같은 증상의 기본 규칙(`KubePodCrashLooping`, `KubeNodeNotReady`, `NodeMemoryHighUtilization` 등)은
  `defaultRules.disabled`로 끈다. 목록 옆 주석이 대신하는 Grafana 규칙이다.
- `KubeCPUOvercommit`·`KubeMemoryOvercommit`·`KubeCPUQuotaOvercommit`·`KubeMemoryQuotaOvercommit`·`KubeletTooManyPods`도 끈다.
  이 규칙들은 requests나 quota를 현재 노드 용량과 비교한다. Auto Mode는 노드 수를 requests에 맞추므로 이 비율은 늘 높고,
  노드가 바뀔 때마다 경보가 켜졌다 꺼졌다 했다(7일 동안 140회 넘게 firing). 실제 상한은 NodePool `spec.limits`이다.
  kube-state-metrics가 이 값을 `karpenter_nodepool_limit{nodepool,resource}`로 내보내고 `NodePoolNearLimit`가 비교한다.
  한도가 없는 pool은 series가 없어 경보도 없다.

### 규칙 작성 규칙

- chart는 alerting 항목을 Helm `tpl`로 렌더한다. Grafana 템플릿 문법은 raw string으로 감싼다.
  예: ``summary: 'Node {{`{{ $labels.node }}`}} is NotReady'``
- 모든 규칙에 `severity`, summary(대상과 값), description(영향과 첫 조치), `__dashboardUid__`·`__panelId__`를 둔다.
  owner가 있는 workload 경보는 변수가 채워진 `dashboard_url`도 둔다.
- UID를 바꾸거나 규칙을 지우면 해당 파일에 `deleteRules`로 옛 UID를 추가한다. Grafana 파일 프로비저닝은 파일에서 사라진 규칙을 지우지 않는다.
  Grafana에서 지워진 것을 확인하면 `deleteRules` 항목을 뺀다.
- 경보 파일은 Secret `grafana-config-secret`을 `subPath`로 mount한다. Grafana는 alerting 프로비저닝을 시작할 때만 읽고,
  grafana chart의 `checksum/config`는 `secret:` 항목을 포함하지 않는다. 그래서 `scripts/gen_values.py`가 alerting 값
  (`values.yaml`과 환경별 렌더 결과의 `grafana.alerting`)의 SHA-256을 Pod annotation `checksum/alerting`에 넣는다.
  규칙·contact point·알림 정책이 바뀌면 이 값이 바뀌고, Argo CD sync가 Grafana Pod를 새로 만든다. 다른 값만 바뀌면 그대로다.
- Deployment는 `Recreate`이므로 Pod를 바꾸는 동안 Grafana UI와 경보 평가가 멈춘다. 2026-12-11 재시작에서는 이전 Pod 종료부터
  scheduler 시작까지 약 14초였고, 30초 평가 주기를 놓치지 않았다.
- sync 후 새 규칙이 로드됐는지 확인한다. Pod가 바뀌지 않았다면 생성된 `charts/grafana/eks/values-eks-demo.yaml`의
  `checksum/alerting`이 갱신됐는지 본다(main push의 build가 생성 파일을 커밋한다). 수동 재시작
  (`kubectl --context eks-demo -n addon-grafana rollout restart deploy/grafana`)은 이 값이 없는 예외 상황에서만 쓴다.

  ```bash
  kubectl --context eks-demo -n addon-grafana rollout status deploy/grafana
  kubectl --context eks-demo -n addon-grafana logs deploy/grafana | grep 'finished to provision alerting'
  ```

## 반영과 검증

대시보드는 두 경로로 프로비저닝한다. 두 경로 모두 코드에서 만들어지므로 Grafana를 재설치해도 같은 대시보드가 생긴다.

| provider | 원본 | 전달 방식 |
|---|---|---|
| `managed` | 이 저장소의 `charts/grafana/dashboards/*.json` | `templates/dashboards.yaml`이 ConfigMap `grafana-dashboards`로 묶고 `/var/lib/grafana/dashboards/managed`에 mount한다 |
| `upstream` | 게시자 원본의 최신 버전: Argo CD `examples/dashboard.json`(master), grafana.com Istio 7639·7645(`revision: latest`) | Pod 시작 시 init container가 영구 볼륨의 `/var/lib/grafana/dashboards/upstream`에 내려받는다 |

- `managed` 대시보드를 바꾸면 ConfigMap이 갱신되고 Grafana가 mount된 파일 변경을 읽는다. Pod를 재시작하지 않는다.
  JSON 파일을 지우면 Grafana에서도 사라진다.
- ConfigMap이 256 KiB를 넘으므로 이 ConfigMap만 `argocd.argoproj.io/sync-options: ServerSideApply=true`로 동기화한다.
  앱 전체에 server-side apply를 켜면 bound PVC의 immutable spec 변경으로 동기화가 실패한다.
- `upstream` 대시보드는 Pod가 시작될 때마다 최신 버전을 받는다. 목록에서 지운 대시보드의 파일은 영구 볼륨에 남으므로,
  Grafana에서 지우려면 provider 이름을 바꾼다.
- UI에서 provisioned dashboard를 수정해도 다음 프로비저닝에서 덮어써진다.

```bash
./scripts/build.sh
./scripts/validate.py -r grafana
python3 -m pytest -q tests/test_node_observability.py tests/test_workload_dashboard.py tests/test_cni_observability.py
```

경보 테스트는 Helm이 렌더한 query·threshold·유지 시간으로 Prometheus 규칙을 만들고 `promtool`로 평가한다.
노드 교체, 짧은 스케줄 대기, 클라이언트 연결 끊김, 단일 컨테이너 재시작처럼 알리지 않아야 할 경우도 검사한다.
로컬 `promtool` 또는 이미 내려받은 `quay.io/prometheus/prometheus:v3.14.0-distroless` 이미지를 사용하며
없으면 테스트를 건너뛴다. 코드·PromQL 검증은 Keep·Slack 전달 성공을 대신하지 않는다.
