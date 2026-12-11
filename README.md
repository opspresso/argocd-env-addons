# argocd-env-addons

Argo CD로 클러스터 addon을 배포하는 GitOps 저장소다. 애플리케이션(서비스) 배포는
`argocd-env-apps` 저장소가 담당한다.

- Argo CD: <https://argo-cd.readthedocs.io/en/stable/getting_started/>
- ApplicationSet: <https://argocd-applicationset.readthedocs.io/en/stable/Getting-Started/>

## 운영 대상

| 플랫폼 | 상태 | 우선순위 | App of Apps | 설치 문서 |
| --- | --- | --- | --- | --- |
| EKS | 운영 중. `eks-demo`(Auto Mode, Kubernetes 1.37, phase `prod`) | 서비스 안정성 | `addons-eks.yaml` → `addons/eks/` | [install/eks](install/eks/README.md) |

운영 클러스터 `eks-demo`의 Argo CD(`argocd.demo.opsp.dev`)가 `addons-eks.yaml`을 동기화한다.
addon 공개 주소는 `*.demo.opsp.dev`를 사용하며 ACM 인증서 `demo.opsp.dev`는
`terraform-env-demo`의 `3-alb`가 발급한다. `env/eks-demo-a.yaml`·`env/eks-demo-b.yaml`은 향후 서비스 클러스터
선언이다.
`local`은 공통 템플릿과 정책 검사에서만 지원하며, 로컬 클러스터용 env·Application·설치
스크립트는 제공하지 않는다.

## addon 목록

`eks-demo`에 배포하는 addon이다(`addons/eks/`). 주소는 `*.demo.opsp.dev`다. ingress gateway의 route는 host 이름과 관계없이
public ALB로 열린다. `*.demo-in.opsp.dev` 이름도 public ALB에 Host header로 보내면 도달하므로 내부 전용 경계가 아니다.
인증이 없는 서비스는 route를 만들지 않고 cluster 안 Service로만 접근한다.

| 분류 | addon | 주소 |
| --- | --- | --- |
| 배포·자동화 | argo-cd, argo-workflows, argo-events, agent-ci, arc-controller·arc-runners(GitHub Actions runner) | argocd, workflows, ci-hooks |
| 개발 도구 | gitlab, gitea, nexus | gitlab, gitea, nexus |
| 관측·경보 | prometheus-stack, grafana, loki, alloy, keep, metrics-server, prometheus-adapter | grafana, keep |
| 인증 | dex, lldap, oauth2-proxy | sso, id, auth |
| 기반 | istio, gateway-api-crds, external-secrets, eks-network-policy, cluster-admission-policies, aws-controllers, kro, storage-class, ingress-class | - |

`backup/`에 보관한 addon(배포하지 않음): argo-rollouts, atlantis, external-dns, jenkins, kite.

## 로그인

플랫폼 Dex(`charts/dex`, `https://sso.demo.opsp.dev`)가 모든 로그인의 OIDC issuer다. 각 addon과 Agent Studio가
Dex의 client이고, Agent 서비스(Memory·Knowledge·Forge·Runway·Models)는 Agent Studio를 거친다. 사용자는 LLDAP 이메일·비밀번호로
한 번 로그인하고, Dex 세션(마지막 사용 후 24시간, 최대 7일)이 남아 있는 동안 어느 서비스도 다시 묻지 않는다.
Dex connector가 하나라 선택 화면 없이 LLDAP 로그인 폼으로 간다. addon 자체의 아이디·비밀번호 폼은 숨긴다.
GitHub 로그인(connector `github`)은 꺼져 있고 설정은 주석으로 남아 있다(`charts/dex`, `env/<cluster>.yaml`의 `sso`).

- 권한은 `env/<cluster>.yaml`의 `sso`로 정한다: `sso.admin_groups`(LLDAP 그룹 `sre`)는 관리자,
  `sso.member_groups`(`dev`)는 일반 사용자·읽기 전용.
- LLDAP 관리자는 Argo CD 관리자(`/k8s/common/admin-user`, `admin-password`)이며 Dex에는 이메일 `lldap.admin_email`로
  로그인한다. 사용자는 관리자가 LLDAP 웹 UI에서 관리한다(`charts/lldap/README.md`). 웹 UI는 관리자만 열 수 있다.
- 관리 도구는 oauth2-proxy가 관리자 로그인으로 막는다(`charts/oauth2-proxy/README.md`). 배포된 대상은 LLDAP 웹 UI와 Nexus이고,
  Atlantis, Argo Rollouts dashboard는 `backup/`에 있다.
- Nexus CE는 OIDC가 없어 oauth2-proxy 뒤에서 LLDAP 아이디 header로 로그인하고, LLDAP을 LDAP 사용자 원천으로 읽어
  그룹을 역할로 쓴다(`charts/nexus/README.md`).
- GitLab CE는 그룹으로 관리자를 정할 수 없어 `gitlab.admins` 목록을 CronJob이 맞춘다.
- Gitea는 로그인할 때마다 `sso.admin_groups`의 그룹(하나)으로 관리자 권한을 맞춘다.
- Keep은 `sso` 그룹이 없는 사용자를 거부한다. 다른 addon은 그룹이 없는 사용자에게 읽기 권한을 준다.
- 각 addon의 로컬 관리자 계정은 비상용이며 비밀번호는 Secrets Manager에 있다. 무작위 값은 `install/eks/secrets.sh`가 만든다.

## 저장소 구조

```text
addons-eks.yaml   # EKS App of Apps 설치 진입점
addons/eks/       # 배포 대상 Argo CD Application/ApplicationSet
backup/           # 배포하지 않는 addon 보관본
charts/<addon>/   # 공용 wrapper Helm chart와 EKS 렌더 결과
env/              # 클러스터별 설정
config/           # Helm 저장소 목록과 chart 버전 감시 목록
scripts/          # 생성·검증·갱신 스크립트
install/eks/      # EKS Argo CD 최초 부트스트랩
docs/             # 운영 기준 문서
requirements/     # Python 실행(runtime.txt)·테스트(dev.txt) 의존성
tests/            # 자동화 테스트
```

배포 여부는 `addons/eks/`에 Application/ApplicationSet이 있는지로 판단한다.
`charts/`에만 있는 chart와 `backup/`의 addon은 배포되지 않는다.

## 설치

[install/eks](install/eks/README.md)의 절차로 Argo CD를 설치한 뒤 App of Apps를 등록한다.

```bash
kubectl apply -n argocd -f https://raw.githubusercontent.com/opspresso/argocd-env-addons/main/addons-eks.yaml
```

App of Apps는 `addons/eks/` 아래 파일을 재귀로 동기화한다. 각 ApplicationSet은
git files generator로 `env/*.yaml`을 읽어 클러스터마다 Application을 만든다.

## 작업 절차

아래 명령은 저장소 루트에서 실행한다. 먼저 Python 의존성을 설치한다.

```bash
python3 -m pip install -r requirements/runtime.txt
```

### 클러스터별 값 변경

`charts/<addon>/<env>/values-<cluster>.yaml`은 **언제나** 생성물이다. 직접 고치면 다음 생성에서
덮어써진다.

1. `charts/<addon>/values-template.yaml.j2` 또는 `env/<cluster>.yaml`을 고친다.
2. 값을 다시 생성한다.

   ```bash
   ./scripts/build.sh                        # 전체 chart
   ./scripts/gen_values.py -p eks -r grafana # 한 chart, 한 플랫폼
   ```

3. [검증](#검증)을 실행하고 생성 결과와 함께 커밋한다.

`build.sh`는 파일만 생성하며 Git index·커밋·원격 저장소를 변경하지 않는다.

### addon 추가

1. `addons/<platform>/<addon>.yaml`에 ApplicationSet을 작성한다. [ApplicationSet 규칙](#applicationset-규칙)을 따른다.
2. `charts/<addon>/Chart.yaml` 초안을 만든다. 이 명령은 새 addon에만 쓴다.
   기존 chart에 실행하면 손으로 다듬은 주석·alias·추가 dependency가 사라진다.

   ```bash
   ./scripts/gen_chart.py -r <addon>
   ```

3. `values.yaml`과 `values-template.yaml.j2`를 작성한다. 클러스터별 값이 없어도 템플릿을 둔다.
4. `./scripts/build.sh`와 [검증](#검증)을 실행한다.
5. upstream chart가 있으면 `config/versions.json`에 감시 항목을 추가한다. 새 Helm 저장소는
   `config/repos.txt`에도 추가한다. [버전 관리](#버전-관리)를 참고한다.

### addon 배포 중지·재개

배포를 멈출 때는 `addons/<platform>/<addon>.yaml`을 지우지 말고 `backup/`으로 옮긴다.
되살릴 때는 반대로 옮긴다. `backup/`의 addon도 CI가 검증하므로 활성화할 때의 route·자원 계약이
유지된다. 단, 보관 chart의 자원 예산은 활성화 전에 실제 부하로 다시 확인한다.

### 인프라 재생성 후 env 갱신

`terraform-env-demo` 산출물(`vpcId`, `acm_arn`, `target_group.*`)은 손으로 넣지 않는다.
인프라를 재생성한 뒤 다음 명령으로 AWS를 조회해 값을 갱신하고, 변경분을 Git에 반영한 뒤
addon을 동기화한다.

```bash
./scripts/update_env.sh
./scripts/build.sh
```

- 이미 값이 들어 있는 키만 교체한다. 새 키는 먼저 `env/<cluster>.yaml`에 추가한다.
- AWS 리소스 이름에는 `aws_environment`(예: `demo`)를 사용한다. 배포 플랫폼인 `env`(예: `eks`)와 다르다.
- VPC나 Target Group 조회에 실패하면 중단한다.

## 구성 규칙

### `env/<cluster>.yaml`

`env/<cluster>.yaml`은 git files generator 입력이자 Jinja2 렌더 입력이다.

- 파일 이름은 클러스터 이름이며 `cluster` 필드와 같아야 한다. 다르면 생성에 실패한다.
- `env` 필드는 플랫폼(`eks`, `local`)이며 렌더 출력 디렉터리가 된다.
  `env`를 바꾸면 옛 디렉터리에 남은 파일은 손으로 지운다.
- 클러스터별 Secrets Manager 경로는 템플릿의 `{{cluster}}`로 만든다. 공통 `values.yaml`에 특정 클러스터의
  경로를 기본값으로 두지 않는다.

### ApplicationSet 규칙

- namespace는 `addon-<name>`이다. upstream 관례가 강한 것만 예외로 한다(`istio-system`, `argocd`).
- label `opspresso.com/group: addons`, `opspresso.com/cluster: {{cluster}}`를 유지한다.
- 관리 클러스터 전용 addon은 `env/eks-demo.yaml`만 나열하고 `name`에 `# only management cluster` 주석을 단다.
- `syncPolicy.automated`는 대부분 켜져 있다. EKS의 `argo-cd`도 자동 sync다.
  켜져 있는 자동 sync를 끄거나 꺼져 있는 것을 켜지 않는다.

### chart 구조

```text
charts/<addon>/
  Chart.yaml                   # wrapper chart. upstream chart를 dependency로 고정
  values.yaml                  # 모든 클러스터 공통 값
  values-template.yaml.j2      # 클러스터별 값의 Jinja2 템플릿
  eks/values-<cluster>.yaml    # EKS 렌더 결과
  README.md                    # (선택) Secrets Manager 시크릿 등록 등 addon별 절차
```

- ApplicationSet은 `values.yaml` → `<env>/values-<cluster>.yaml` 순으로 병합한다.
- 덮어쓸 값이 없는 chart도 템플릿을 둔다(`# no cluster-specific overrides`). `valueFiles`에 적힌
  파일이 없으면 Argo CD sync가 실패한다.
- 이 저장소에는 `values-<phase>.yaml`이 없다. phase는 `argocd-env-apps` 전용 개념이다.
- `Chart.yaml`의 `version`은 upstream chart 버전과 같다. 매니페스트만 담는 chart
  (`ingress-class`, `storage-class`)는 `raw` chart 버전을 쓴다.

### 리소스 정의 순서

1. addon의 전용 chart와 values 옵션을 우선 사용한다. HTTPRoute, ServiceMonitor,
   PrometheusRule처럼 chart가 제공하는 리소스를 별도로 중복 정의하지 않는다.
2. 전용 옵션이 없는 리소스는 `https://opspresso.github.io/helm-charts/`의 `raw` chart `0.2.5`를
   dependency로 추가하고 `raw.resources`에 선언한다. 일반 리소스를 addon의
   `extraObjects`·`extraManifests`에 넣지 않는다.
3. wrapper에 `templates/`를 만들지 않는다. `raw`에는 `resources`만 쓰고 `raw.templates`는 쓰지 않는다.
   `app` chart를 쓰는 addon(`lldap`, `nexus`)은 HTTPRoute·Job·별도 ExternalSecret을 `raw`가 아니라 app chart의
   `routing.httpRoute`(경로별 규칙은 `rules`)·`jobs`·`extraExternalSecrets`로 선언한다. app chart가 라벨·이미지·
   Service·secretStore 기본값을 채운다.
   환경 분기와 클러스터별 값은 `values-template.yaml.j2`에서 채운다. 공통·환경별 리소스 목록이 함께
   필요하면 raw alias로 분리한다. Helm의 values 목록은 병합되지 않고 뒤의 목록으로 교체되기 때문이다.

raw로 관리하는 예는 다음과 같다. 모두 전용 chart가 지원하지 않는 API다.

- EKS Auto Mode의 `TargetGroupBinding`
- Alloy의 `ApplicationNetworkPolicy`

addon chart가 렌더링하는 route·rule과 리소스 이름은 upstream 규칙을 따른다. URL·backend
Service·경보 그룹은 환경 설정에서 관리한다.

| addon | values 키 | 리소스 이름 |
| --- | --- | --- |
| Grafana·Atlantis | `route` | upstream 기본 |
| Argo CD·Rollouts | `httproute` | upstream 기본 |
| Argo Workflows | `httproute` | `argo-workflows-server` |
| Prometheus | `route` | `prometheus-prometheus` |
| Prometheus | `additionalPrometheusRulesMap` | `prometheus-agent-platform-workloads` (Agent 실행 경보) |

## 플랫폼별 리소스 규칙

### EKS

공통 `values.yaml`은 EKS 기본값이다. EKS는 기존 chart 기본값·env 설정·autoscaling 동작을 유지한다.
일반·init·테스트 컨테이너에는 양수 CPU/memory requests와 memory limit이 필요하다. CPU limit은
필수가 아니다. 구성별 예산과 확장 기준은 [Production addon 용량](docs/production-capacity.md)을 따른다.

### local

- env에 전역 `resources.enabled: false`, `autoscaling.enabled: false`를 선언하고 모든 chart가
  이 값을 따른다. Argo CD를 포함해 chart별로 같은 스위치를 두지 않는다.
- 컨테이너·초기화 컨테이너·Job·operator가 만드는 Pod에 CPU·메모리 requests/limits를 만들지 않는다.
- HPA·VPA·KEDA autoscaler를 만들지 않는다.
- PVC의 storage 요청은 유지한다.

`scripts/validate.py`는 실제 렌더 결과로 이 규칙을 검사한다. 새 chart와 upstream 갱신에도 같은
검사가 적용된다.

## 플랫폼별 운영 메모

### EKS 모니터링

- Grafana는 `https://grafana.demo.opsp.dev`에서 클러스터 안의 Prometheus와 Loki를 조회한다.
  경보를 평가해 Keep으로 보내고, Slack 알림은 Keep이 보낸다. 홈 대시보드는 System Overview다. 대시보드와 경보 목록은
  [grafana README](charts/grafana/README.md)에 있다.
- Prometheus(`prometheus-stack`)는 클러스터·addon 메트릭과 앱 ServiceMonitor를 수집한다.
- Alloy는 모든 노드의 Pod 로그를 Loki로 전송한다. Loki와 Prometheus는 cluster 안 Service로만 접근한다
  (`http://loki.addon-loki.svc.cluster.local:3100`). 둘 다 인증이 없고, ingress gateway의 route는 host 이름과 관계없이
  public ALB로 열리므로 route를 만들지 않는다.
- 저장소 크기와 보존 기간은 [Production addon 용량](docs/production-capacity.md)을 따른다.

### EKS Auto Mode NetworkPolicy

`addons/eks/eks-network-policy.yaml`은 `kube-system/amazon-vpc-cni` ConfigMap으로 관리형 Network
Policy Controller를 활성화한다. NodeClass의 `networkPolicy: DefaultAllow`만으로는 NetworkPolicy가
적용되지 않는다. [AWS 설정 계약](https://docs.aws.amazon.com/eks/latest/userguide/auto-net-pol.html)을
따르며, AWS가 controller와 node agent를 관리하므로 별도 CNI·DaemonSet을 설치하지 않는다.

활성화하면 클러스터에 이미 선언된 모든 NetworkPolicy가 적용된다. 동기화 후 다음을 확인한다.

1. `kubectl get policyendpoints -A`로 정책 반영을 확인한다.
2. 다음 경로가 성공하는지 확인한다.
   - Forge controller의 전용 실행 namespace Pod 생성·exec
   - Sandbox → Forge 모델 Gateway
   - Argo CD 내부 통신
   - Studio → 서비스 API/MCP, 서비스 → Studio 정책 callback
3. Studio·Memory·Knowledge에 Sandbox 관리 권한이 없는지 확인한다.

### 노드 agent 권한 제한 (cluster-admission-policies)

`addons/eks/cluster-admission-policies.yaml`은 클러스터 전체에 적용할 ValidatingAdmissionPolicy를 설치한다. AppProject
`addons`가 모든 cluster resource를 허용하므로 AppProject는 바꾸지 않는다.

`efs-csi-node-own-node`는 EFS CSI node DaemonSet(EKS addon `aws-efs-csi-driver`, terraform-env-demo `demo/5-eks`)의
ServiceAccount `efs-csi-node-sa`를 제한한다. 이 계정의 ClusterRole은 모든 Node를 patch할 수 있다. driver에 필요한 것은
자기 Node에서 시작 taint `efs.csi.aws.com/agent-not-ready`를 지우는 것뿐이다. 이 권한이 노출되면 다른 Node의 label·taint를
바꿔 Pod를 공격자가 장악한 노드로 끌어올 수 있다. policy는 다음을 요구한다.

- 요청한 Pod token의 node 이름(`authentication.kubernetes.io/node-name`)과 대상 Node가 같다. Pod에 묶인 token만 이 값을
  가진다(feature `ServiceAccountTokenPodNodeInfo`).
- taint는 줄기만 하며, 지울 수 있는 taint는 `efs.csi.aws.com/agent-not-ready`뿐이다.
- label·annotation·finalizer·owner reference와 `unschedulable`·`providerID`·`podCIDRs`를 바꾸지 않는다. 없는 객체를 가리키는
  owner reference는 garbage collector가 Node를 지우게 한다.

`failurePolicy: Fail`이고 `efs-csi-node-sa`의 요청에만 적용한다. 동기화 후 다음을 확인한다.

1. `kubectl -n kube-system get ds efs-csi-node`의 desired와 ready가 같다.
2. 10분 동안 `kubectl -n kube-system logs -l app=efs-csi-node -c efs-plugin`에 `Forbidden`이나 `denied request`가 없다.
3. 다른 Node patch는 거부된다:
   `kubectl patch node <다른 node> --type=merge -p '{"metadata":{"labels":{"x":"y"}}}' --dry-run=server --as=system:serviceaccount:kube-system:efs-csi-node-sa --as-user-extra=authentication.kubernetes.io/node-name=<efs Pod의 node>`

### Agent Runway 전용 리소스 (kro·ACK·chart)

`addons/eks/kro.yaml`은 kro와 플랫폼 ResourceGraphDefinition을, `addons/eks/aws-controllers.yaml`은 ACK(AWS Controllers for
Kubernetes) controller를 namespace `addon-aws-controllers`에 설치한다. Agent Runway는 `app-<slug>-<env>` namespace에 `RdsPostgres`·`S3Bucket`·`DynamoTable`(`kro.run/v1alpha1`) 인스턴스를 GitOps로 만들고
그 status를 읽는다([agent-platform 리소스 계약](https://github.com/opspresso/agent-platform/blob/main/docs/DELIVERY_RESOURCES.md)).

ApplicationSet `project-resources`는 `argocd-env-projects`의 `projects/<slug>/<env>/resources/<name>.yaml`마다 Application `res-<리소스 ID>`를 만든다.
Application은 그 파일이 고정한 `postgres`·`valkey` chart(opspresso/helm-charts)를 환경 namespace에 설치한다. 파일을 지우면 workload와 볼륨이 함께 삭제된다.

- kro는 `rbac.mode: aggregation`으로 실행한다. RGD가 만드는 종류의 권한은
  `rbac.kro.run/aggregate-to-controller: "true"` label의 ClusterRole로 추가한다.
- `charts/aws-controllers`는 ACK 서비스별 chart를 alias dependency로 두고 `<service>.enabled`로 켠다. 지금은 `rds`·`s3`·`dynamodb`가 켜져 있다.
  controller마다 ServiceAccount `ack-<service>-controller`, IAM 역할 `pod-role--ack-<service>`, Pod Identity association이 따로 있다.
  권한을 한 역할에 합치지 않는다.
- ACK RDS는 `DBInstance`만, ACK S3는 `Bucket`만, ACK DynamoDB는 `Table`만 reconcile한다.
  IAM 역할 `pod-role--ack-rds`·`pod-role--ack-s3`·`pod-role--ack-dynamodb`는 `terraform-env-demo`의 `4-role`이 만들고,
  Pod Identity association(`addon-aws-controllers`/`ack-<service>-controller`)은 `5-eks`가 만든다.
- `RdsPostgres` 인스턴스는 parameter group `delivery_resources.rds.parameter_group`(`rds.force_ssl=1`)으로 TLS 없는 연결을 거부한다.
  앱 연결 정보는 `sslmode=require`를 쓴다. 다른 namespace의 접근은 네트워크가 아니라 인스턴스별 자격 증명과 TLS로 거부된다
  (security group은 cluster primary SG 전체, 즉 모든 Pod의 5432를 받는다).
- 인스턴스를 지우면(리소스 삭제, 또는 환경의 Application 삭제로 인한 cascade) ACK가 final snapshot
  `<DB 식별자>-final-<인스턴스 UID>`를 남기고 RDS를 지운다. snapshot은 직접 지울 때까지 남고 비용이 든다.
- `rds-postgres` RGD는 `env/<cluster>.yaml`의 `delivery_resources.rds.security_group_id`가 있을 때만 렌더한다.
  `terraform-env-apps/demo/8-app-delivery`를 적용한 뒤 그 output `rds_security_group_id`를 넣고 `./scripts/build.sh`를 실행한다.
- `DynamoTable` 인스턴스는 on-demand DynamoDB table `app-<SHA-256 앞 32 hex>`를 만든다. 앱은 공유 Pod Identity 역할
  `agent-runway-tenant-objects`로 접근하며, IAM은 table tag `kubernetes-namespace`가 Pod의 namespace와 같을 때만 허용한다.
  지우면 backup 없이 데이터가 사라진다.
- `S3Bucket` 인스턴스는 전용 S3 bucket `<cluster>-<SHA-256 앞 32 hex>`를 만든다. public access 차단, SSE-S3, `BucketOwnerEnforced`,
  ABAC를 켜고 tag `eks-cluster-name`·`kubernetes-namespace`·`agent-runway-resource`를 붙인다. 앱은 공유 Pod Identity 역할
  `agent-runway-tenant-objects`로 접근하며, IAM은 bucket tag `kubernetes-namespace`가 Pod의 namespace와 같을 때만 허용한다.
  bucket 이름에 namespace를 넣지 않는다. ACK는 같은 이름의 기존 bucket을 자기 것으로 받아들이므로, 다른 namespace와 이름이 겹칠 수 있는
  규칙(`<cluster>-<namespace>-<name>`)은 다른 테넌트의 bucket을 넘겨받을 수 있다.
- `S3Bucket`을 지우면 ACK가 bucket을 지운다. 객체가 남아 있으면 S3가 삭제를 거부하고 ACK가 계속 다시 시도하므로, 인스턴스는
  `status.message`(`BucketNotEmpty`)와 함께 남는다. 데이터를 지우지 않는다. 앱이나 운영자가 모든 객체(버전 포함)를 지우면 삭제가 끝난다.
  환경 Application 삭제로 인한 cascade도 같다. `s3-bucket` RGD는 네트워크 리소스가 필요 없어 항상 렌더한다.
- 확인: `kubectl get rgd`의 state가 `Active`이고, 인스턴스의 `Ready` condition이 `True`이며
  `status.address`·`status.port`(RdsPostgres), `status.bucketName`(S3Bucket), `status.tableName`(DynamoTable)가 채워진다. 실패는 `status.terminal`·`status.message`로 확인한다.

#### ACK 컨트롤러 추가

예: SQS(`sqs-chart`)를 추가한다. 순서대로 진행한다.

1. `terraform-env-demo`
   - `4-role/policies/ack-sqs.json`에 그 서비스에 필요한 최소 권한을 쓴다. 역할 `pod-role--ack-sqs`는 4-role이 만든다.
   - `5-eks/70-pod-identity.tf`의 `demo_targets`에 association(`addon-aws-controllers`/`ack-sqs-controller`)을 추가한다.
   - 둘 다 적용한다. association이 없으면 controller가 AWS credential을 받지 못해 CrashLoop이 된다.
2. `charts/aws-controllers/Chart.yaml`에 dependency를 추가한다. `name: sqs-chart`, `alias: sqs`, `condition: sqs.enabled`,
   `repository: oci://public.ecr.aws/aws-controllers-k8s`, 고정 버전을 쓴다.
3. `charts/aws-controllers/values.yaml`에 `sqs:` 블록을 추가한다. 다음 값을 넣는다.
   - `enabled: true`
   - `fullnameOverride: ack-sqs-controller`
   - `serviceAccount.name: ack-sqs-controller`
   - `reconcile.resources`: 쓸 종류만
   - `installScope: cluster`, `enableCARM: false`
   - requests·limits
   
   `values-template.yaml.j2`에는 `sqs.aws.region`을 추가한다.
4. `config/versions.json`에 `sqs-chart` 항목(`type: oci`, `path: aws-controllers`, `wrapper: false`)을 추가한다.
   wrapper `version`은 `rds-chart`를 따른다. `wrapper: false` 항목은 `scripts/update_charts.sh`가 그 controller의 dependency 줄만 갱신한다.
5. 새 종류를 RGD로 쓰면 `charts/kro`에 집계 ClusterRole 규칙과 RGD를 추가하고, `charts/argo-cd` AppProject `projects`에 인스턴스 종류를 허용한다.
6. `./scripts/build.sh`, `./scripts/validate.py -r aws-controllers`, `python3 -m pytest -q`를 실행한다.
   배포 뒤 `kubectl -n addon-aws-controllers get deploy ack-sqs-controller`가 Ready인지 확인한다.

## 검증

`scripts/validate.py`는 ApplicationSet과 같은 valueFiles 조합으로 `helm template`을 실행한다.
values 파일 누락이나 chart 오류를 Argo CD sync 전에 찾는다. upstream chart는
`helm dependency update`로 내려받으며 결과물(`charts/*/charts/`, `charts/*/Chart.lock`)은 Git에서 제외된다.

```bash
./scripts/validate.py                      # addons/ 전체
./scripts/validate.py -r grafana           # 한 chart
./scripts/validate.py -d addons -d backup  # 보관 addon 포함 (CI와 같음)
```

다음 경우 실패한다.

- 필수 템플릿 변수가 없거나 `env/<cluster>.yaml`의 파일 이름과 `cluster`가 다를 때
- 템플릿 없이 렌더 결과 디렉터리만 있는 chart가 있을 때
- 검증 디렉터리가 없거나 검사할 Application이 없을 때
- 렌더 결과가 [플랫폼별 리소스 규칙](#플랫폼별-리소스-규칙)을 어길 때

자동화 테스트에는 Helm, jq, yq v4, OpenSSL이 필요하다. AWS·Kubernetes 변경은 모의 명령으로 대체한다.
일부 테스트는 `validate.py`가 준비한 Helm 의존성을 사용하므로 검증 후에 실행한다.

```bash
python3 -m pip install -r requirements/dev.txt
python3 -m pytest -q
```

### CI

| workflow | 실행 시점 | 동작 |
| --- | --- | --- |
| `push.yml` (build) | `main` push | 값 생성 → `validate.py -d addons -d backup` → 테스트. 모두 성공하면 생성된 `charts/*/*/values-*.yaml`만 `nalbam-bot`이 커밋 |
| `validate.yml` | 수동 (`workflow_dispatch`) | 같은 검사를 읽기 권한으로 실행. 커밋하지 않음 |
| `versions.yml` | 매일 UTC 22:00, 수동 | upstream 최신 버전 조회 후 버전 표 갱신. [버전 관리](#버전-관리) 참고 |

Pull request는 CI를 시작하지 않는다. PR에 렌더 결과가 빠져 있어도 main push의 build가 렌더한 뒤
검증한다. 로컬에서 렌더해 함께 커밋하면 diff로 결과를 검토할 수 있다.

## 관련 문서

- [Production addon 용량](docs/production-capacity.md): EKS addon 자원 예산·확장 기준
- [Kubernetes monitoring](docs/kubernetes-monitoring.md): 클러스터·워크로드 대시보드와 중요 알림
- [Workspace와 Agent 서비스 관측성](docs/workspace-observability.md): Workspace·Agent 서비스 지표와 경보
- chart별 절차: [alloy](charts/alloy/README.md), [arc-runners](charts/arc-runners/README.md), [argo-cd](charts/argo-cd/README.md),
  [gitea](charts/gitea/README.md), [gitlab](charts/gitlab/README.md), [grafana](charts/grafana/README.md), [keep](charts/keep/README.md),
  [dex](charts/dex/README.md), [lldap](charts/lldap/README.md), [nexus](charts/nexus/README.md), [oauth2-proxy](charts/oauth2-proxy/README.md)
- 보관 chart: [atlantis](charts/atlantis/README.md), [jenkins](charts/jenkins/README.md)

관련 저장소:

- `terraform-env-demo`: EKS·VPC·ALB·IAM Role. `env/*.yaml`에 들어가는 ARN의 출처
- `argocd-env-apps`: 애플리케이션 배포
- `opspresso/helm-charts`: `gateway-api-crds` 등 자체 chart

## 버전 관리

아래 표는 `scripts/update_versions.py`가 `config/versions.json`을 기준으로 생성한다. 직접 고치지 않는다.

- 표의 행은 감시 목록이며 배포 목록이 아니다. 배포 여부는 `addons/`로 판단한다.
- 감시 목록의 key가 chart 디렉터리 이름과 다르면 `path` 필드로 맞춘다(`istiod` → `istio`).
- `raw` chart만 쓰는 매니페스트 chart는 `raw`가 `opspresso/helm-charts`의 고정 사본(0.2.5)이라 감시하지 않는다.
- 표와 `Chart.yaml`이 다르면 `Chart.yaml`이 기준이다.

| 열·표시 | 의미 |
| --- | --- |
| `CURRENT` | `charts/<NAME>/Chart.yaml`의 version. 비어 있으면 chart가 아직 없다 |
| `LATEST` | upstream 저장소의 최신 버전. 괄호는 app version |
| ✅ / 빈칸 / 🔒 / ⚪ | 최신 / 업그레이드 가능 / 잠금(`locked`) / 비활성(`disabled`) |

### 버전 조회

`versions.yml`이 매일 UTC 22:00(한국 시간 다음 날 07:00)에 조회하고, 갱신분을 `nalbam-bot`이 main에
커밋한다. 조회에 실패한 chart가 있으면 run은 실패로 표시되지만 성공한 chart의 갱신분은 커밋된다.
바로 갱신하려면 수동으로 실행한다.

```bash
cat config/repos.txt | xargs -I {} bash -c 'helm repo add {}'
helm repo update

./scripts/update_versions.py
```

로컬에 같은 이름의 Helm 저장소가 다른 URL로 등록되어 있으면 `helm repo add`가 갱신하지 않아 다른
결과가 나올 수 있다. `helm repo list`로 URL이 `config/repos.txt`와 같은지 확인한다.

감시 항목에 `"type": "oci"`를 지정하면 `helm show chart`로 OCI 레지스트리를 조회한다. 로그인이 필요한
레지스트리는 먼저 `helm registry login`을 실행한다. 로그인하지 못하면 해당 chart만 실패로 집계된다.

OCI 항목의 최신 버전은 chart 메타데이터의 `version`이 아니라 Helm이 받은 레지스트리 태그다. Helm은 OCI dependency를
태그로 찾기 때문이다. 예: kro는 메타데이터 `v0.10.0`인 chart를 태그 `0.10.0`으로 게시한다. `Chart.yaml`에 `v0.10.0`을 쓰면
`helm dependency update`가 `not found`로 실패한다.

#### 감시 항목 필드

| 필드 | 의미 |
| --- | --- |
| `chart` | Helm repo의 `<repo>/<chart>`, 또는 OCI 레지스트리 경로(`type: oci`). OCI 항목은 key가 chart 이름이다 |
| `path` | chart 디렉터리 이름. key와 다를 때만 쓴다(`istiod` → `istio`) |
| `wrapper` | `false`면 wrapper `version`이 아니라 같은 이름의 dependency 버전 하나만 감시·갱신한다. 한 chart에 controller 여러 개를 둔 `aws-controllers`가 쓴다. wrapper `version`은 `wrapper: false`가 아닌 항목(`rds-chart`)을 따른다 |
| `locked` | `true`면 `update_charts.sh`가 건너뛴다. 업그레이드를 보류할 근거가 있을 때만 쓰고, 근거와 해제 조건을 아래 [잠금 항목](#잠금-항목)에 적는다 |
| `disabled` | `true`면 최신 버전을 조회하지 않는다 |
| `current`·`version`·`app_version` | `update_versions.py`가 쓰는 캐시. 직접 고치지 않는다 |

#### 잠금 항목

현재 잠금 항목은 없다. 잠글 때는 항목·근거·해제 조건을 이 절에 표로 추가한다.

### 버전 업그레이드

`update_versions.py`는 `Chart.yaml`을 수정하지 않는다. 기록된 최신 버전을 `Chart.yaml`에 반영하려면
다음 스크립트를 실행한다. `jq`와 `yq` v4가 필요하다.

```bash
./scripts/update_charts.sh --dry-run          # 변경 대상만 출력
./scripts/update_charts.sh --chart istio      # 한 chart
./scripts/update_charts.sh                    # 전체
```

- `--chart`에는 감시 목록의 key, chart 디렉터리 이름, upstream chart 이름을 지정할 수 있다.
- 같은 upstream 저장소의 동일 버전 dependency를 함께 갱신한다(istio의 `base`·`istiod`·`gateway`).
  같은 chart의 다른 감시 항목이 추적하는 dependency는 버전이 같아도 건드리지 않는다.
- `wrapper: false` 항목은 그 dependency 줄만 갱신한다.
- `locked`·`disabled` 항목과 로컬 chart가 없는 항목은 건너뛴다.
- 기록된 `current`와 `Chart.yaml`이 다르면 중단한다. 먼저 `update_versions.py`를 실행한다.
- 반영 후 [클러스터별 값 변경](#클러스터별-값-변경)과 같은 방법으로 값 생성·검증을 실행한다.
  표의 `CURRENT`는 다음 `update_versions.py` 실행 때 갱신된다.

<!--- BEGIN_VERSION --->
| NAME | | CURRENT | LATEST |
| --- | - | --- | --- |
| alloy |  | 1.16.0 | 1.16.1 (v1.22.1) |
| argo-cd |  | 10.18.0 | 10.20.9 (v3.6.6) |
| argo-events | ✅ | 2.4.28 | 2.4.28 (v1.9.11) |
| argo-rollouts | ✅ | 2.43.12 | 2.43.12 (v1.10.2) |
| argo-workflows |  | 2.0.18 | 2.0.21 (v4.1.7) |
| atlantis |  | 7.4.0 | 7.9.0 (v0.50.0) |
| aws-controllers (dynamodb-chart) |  | 1.16.0 | 1.17.0 (1.17.0) |
| external-dns |  | 1.23.0 | 1.24.0 (0.24.0) |
| external-secrets | ✅ | 2.15.0 | 2.15.0 (v2.15.0) |
| gateway-api-crds |  | 1.6.3 | 2.0.0 (v1.6.3) |
| arc-runners (gha-runner-scale-set) | ✅ | 0.15.1 | 0.15.1 (0.15.1) |
| arc-controller (gha-runner-scale-set-controller) | ✅ | 0.15.1 | 0.15.1 (0.15.1) |
| gitea | ✅ | 12.7.0 | 12.7.0 (1.27.0) |
| gitlab |  | 10.5.7 | 10.6.4 (v19.6.3) |
| grafana | ✅ | 10.5.15 | 10.5.15 (12.3.1) |
| istio (istiod) |  | 1.32.0 | 1.32.1 (1.32.1) |
| jenkins |  | 5.13.3 | 5.14.30 (2.580.3) |
| keep | ✅ | 0.1.97 | 0.1.97 (0.54.3) |
| kite |  | 0.18.0 | 0.20.0 (v0.20.0) |
| kro | ✅ | 0.10.0 | 0.10.0 (v0.10.0) |
| loki |  | 7.6.0 | 7.7.0 (3.6.20) |
| metrics-server | ✅ | 3.14.0 | 3.14.0 (0.9.0) |
| oauth2-proxy | ✅ | 10.7.4 | 10.7.4 (7.15.6) |
| prometheus-adapter |  | 5.4.2 | 5.4.3 (v0.12.0) |
| prometheus-stack |  | 93.3.1 | 96.1.0 (v0.95.2) |
| aws-controllers (rds-chart) |  | 1.15.1 | 1.16.0 (1.16.0) |
| aws-controllers (s3-chart) |  | 1.16.0 | 1.17.0 (1.17.0) |
| vllm-stack |  |  | 0.1.14 |
<!--- END_VERSION --->


### ACK 차트의 레지스트리 요청 제한

Helm 검증은 배포 설정에 고정한 OCI 차트를 받습니다. public ECR가 ACK 의존성 요청을 HTTP 429로 거부하면 검증기는 해당 컨트롤러의 공식 GitHub 릴리즈에서 같은 버전을 받아 패키징합니다. `scripts/ack_chart_packages.py`는 릴리즈 커밋과 OCI 패키지의 **모든 파일 경로와 파일별 SHA-256**을 대조합니다. 일치해야 전체 Helm 렌더와 정책 검사를 계속합니다. Argo CD의 배포 원본은 Chart.yaml의 OCI 주소입니다.

ACK 버전을 올릴 때는 새 OCI 패키지에 `payload_digest`를 적용하고 GitHub 릴리즈 커밋에서 만든 패키지와 같은지 확인해 `RELEASES`를 갱신합니다. 등록하지 않은 버전이나 바이트 차이는 복구 실패로 보고합니다.
