# CLAUDE.md

EKS 클러스터의 **addon** 을 Argo CD 로 배포하는 GitOps 저장소.

> 애플리케이션(서비스) 배포는 `argocd-env-apps` 저장소가 담당한다.
> 두 저장소는 디렉토리 모양이 닮았지만 **chart 규칙이 다르다** — 마지막 절 참고.

## 저장소 구조

```
addons-eks.yaml        # EKS App of Apps. `addons/eks/` 를 sync
addons/eks/<addon>.yaml # EKS addon 별 ApplicationSet
backup/<addon>.yaml    # 배포하지 않는 addon 의 ApplicationSet 보관소
charts/<addon>/        # 공용 wrapper Helm chart
charts/<addon>/eks/    # EKS 렌더 결과
env/<cluster>.yaml     # 클러스터별 변수. git files generator 입력이자 Jinja2 렌더 입력
install/eks/           # EKS Argo CD 최초 부트스트랩
scripts/gen_chart.py       # addons/eks/<addon>.yaml → charts/<addon>/Chart.yaml 초안 생성
scripts/gen_values.py      # 공용 템플릿 × env/*.yaml → charts/<addon>/<env>/...
scripts/validate.py        # ApplicationSet 과 같은 조합으로 helm template 검증
scripts/workload_policy.py # 플랫폼별 workload 정책 검사
scripts/build.sh           # 모든 chart 에 scripts/gen_values.py 실행. Git 상태는 변경하지 않음
scripts/update_env.sh      # AWS 조회 결과로 env/*.yaml 의 vpcId·acm_arn·target_group 갱신
scripts/update_versions.py # config/versions.json 기준으로 upstream 최신 버전 조회, README 버전 테이블 갱신
scripts/update_charts.sh  # 기록된 최신 버전을 charts/*/Chart.yaml 에 반영
config/versions.json       # scripts/update_versions.py 의 감시 목록. upstream chart 경로 + 버전 캐시
config/repos.txt           # scripts/update_versions.py 가 조회할 helm repo 목록 (helm repo add 입력)
requirements/{runtime,dev}.txt # Python 실행·테스트 의존성
tests/                    # 자동화 테스트
```

배포 여부는 `addons/`의 Application/ApplicationSet으로 판단한다. `charts/`에만 있는
chart는 배포되지 않으며, `backup/`은 미배포 ApplicationSet 보관소다.
운영 클러스터는 EKS `eks-demo`이며 같은 클러스터의 Argo CD가 `addons-eks.yaml`을 동기화한다.
`local` 템플릿·정책 지원은 남아 있지만 로컬 클러스터의 env·Application·설치 스크립트는 제공하지 않는다.

인증: LLDAP(`charts/lldap`, `id.demo.opsp.dev`) → 플랫폼 Dex(`charts/dex`, `sso.demo.opsp.dev`, connector `lldap`, 로그인 ID 는 `mail`)
→ 각 OIDC client(`argo-cd`·`argo-workflows-sso`·`grafana-sso`·`keep-sso`·`gitlab-sso`·`gitea-sso`·`jenkins-sso`·`oauth2-proxy-sso`·`agent-studio`·`agentops-identity`).
Agent 서비스는 AgentOps Identity(`agentops-identity`)를 거친다. `agent-studio` client 는 Studio v0.276.0 전환 뒤 쓰지 않는다. Dex 세션(Kubernetes storage)이 한 번의 로그인을 모든 client 에 유지한다.
Argo CD 내장 Dex 는 끈다(`oidc.config`). GitHub connector 는 꺼져 있고 설정은 주석으로 남아 있다(`charts/dex`, `env/<cluster>.yaml` 의 `sso`).
권한은 `env/<cluster>.yaml` 의 `sso`: `sso.admin_groups` 는 관리자, `sso.member_groups` 는 일반·읽기 전용.
LLDAP 그룹은 이름 그대로 들어온다. LLDAP 관리자·Dex bind 사용자는 Argo CD 관리자(`/k8s/common/admin-user`·`admin-password`)다.
자체 로그인이 없는 서비스는 `oauth2-proxy` 가 막는다. GitLab CE 의 관리자는 `gitlab.admins` 목록을 CronJob 이 맞춘다.
Nexus CE 는 oauth2-proxy 뒤의 Remote User Token 으로 로그인하고 LLDAP 을 LDAP 사용자 원천으로 읽어 `sso` 그룹을 역할로 쓴다 (`charts/nexus/README.md`).

설치(`install/eks`)는 Secrets Manager 가 비어 있어도, 값이 있어도 같은 명령으로 실행한다. 클러스터 설정은 `env/eks-demo.yaml` 에서 읽고,
만들 수 있는 Secrets Manager 값은 `token.sh`·`secrets.sh` 가 없을 때만 만든다. 배포 addon 이 새 Secrets Manager 시크릿을 읽으면
`secrets.sh` 에 생성을 추가하거나 외부 발급 값으로 등록한다(`install/eks/tests/test_empty_secrets.py` 가 검사).

경보: Slack 경보는 Keep 만 보낸다. Grafana·Alertmanager·Argo CD 는 Keep 으로만 보내고, Keep workflow 가 Slack 메시지와
kube-sre 호출을 만든다 (`charts/keep/README.md`).
`gitlab` 은 공식 GitLab chart(CE)에 같은 release 의 PostgreSQL·Valkey 와 S3 를 붙인다 (`charts/gitlab/README.md`).
`gitea` 는 공식 Gitea chart 에 같은 release 의 PostgreSQL 과 gp3 PVC 를 붙이고, 관리자는 `sso.admin_groups` 그룹으로 정한다 (`charts/gitea/README.md`).

istio-ingressgateway 가 직접 만든 502~504 응답과 route 가 없는 호스트의 404(response flag `NR`)는
브라우저 요청(`Accept: text/html`)에 한해 `charts/istio/unavailable-page.html` 로 바뀐다 (`EnvoyFilter/unavailable-page`).
페이지는 상태 코드로 화면을 고른다. 502~504 는 광속 이동 화면을 보여 주고 서비스가 응답할 때까지 URL 을 다시 확인한다.
404 는 우주 미아 화면을 보여 주고 자동으로 다시 확인하지 않는다. 앱이 직접 보낸 응답, ext_authz(oauth2-proxy) 거부,
RBAC 거부는 바꾸지 않는다. oauth2-proxy 에 연결할 수 없으면 `statusOnError: "503"` 으로 502~504 화면을 보여 준다.
페이지 문구는 한국어·영어만 두고, 글꼴·스크립트·이미지를 외부에서 받지 않는다.
템플릿이 이 파일을 include 하므로 수정 후 `./scripts/gen_values.py -p eks -r istio` 를 돌린다.
Envoy 가 `%COMMAND%` 를 치환하므로 파일에 허용된 명령 외의 `%` 를 쓰지 않는다 (`tests/test_unavailable_page.py` 가 검사).

## charts 규칙

```
charts/<addon>/
  Chart.yaml                    # wrapper chart. upstream chart 를 dependency 로 고정
  values.yaml                   # 모든 클러스터 공통 값
  values-template.yaml.j2       # Jinja2 템플릿 (렌더 소스)
  eks/values-<cluster>.yaml     # EKS 렌더 결과
  README.md                     # (선택) 해당 addon 이 요구하는 Secrets Manager 시크릿 등록 절차
```

**이 저장소에는 `values-<phase>.yaml` 도 `versions-<phase>.json` 도 없다.** phase 개념은
`argocd-env-apps` 전용이다.

### 파일별 편집 규칙

| 파일 | 직접 수정 |
|---|---|
| `Chart.yaml` | O |
| `values.yaml` | O |
| `values-template.yaml.j2` | O |
| `<env>/values-<cluster>.yaml` | **X** — 언제나 생성물 |

**`<env>/values-<cluster>.yaml` 은 예외 없이 `values-template.yaml.j2` 의 렌더 결과다.**
클러스터별 값을 바꾸려면 템플릿을 고치고 `./scripts/build.sh` 를 돌린다. 렌더 결과를 직접 고치면
다음 build 에서 덮어써진다. `scripts/validate.py` 가 이 규칙을 검사하므로, 템플릿 없이 env 디렉토리만
있는 chart 는 CI 에서 실패한다.

클러스터별로 덮어쓸 값이 없는 chart 도 템플릿을 둔다 (`# no cluster-specific overrides` 한 줄).
ApplicationSet 의 `valueFiles` 에 적힌 파일이 없으면 Argo CD 가 sync 에 실패하기 때문이다.

### Chart.yaml

- `version` 은 upstream chart 버전과 같은 값을 쓴다 (예: argo-cd → `"10.2.2"`).
  순수 매니페스트만 담는 chart(`ingress-class`, `storage-class`)는 `raw` chart 버전을 쓴다. `raw`는 보관된 incubator/raw 0.2.5를 `opspresso/helm-charts`에 옮긴 사본이다.
- dependency 이름이 디렉토리 이름과 다르면 `alias` 로 맞춘다
  (예: `kube-prometheus-stack` → `prometheus-stack`). 한 chart 를 두 번 쓰면 `alias` 로 구분한다
  (istio 의 `raw` / `tgb`).
- 버전 옆 `# helm chart <name> version` 주석을 유지한다.
- `scripts/gen_chart.py -r <addon>` 은 ApplicationSet 에서 Chart.yaml 초안을 만들어 주는 도구다.
  기존 chart 를 갱신할 때 돌리면 손으로 다듬은 내용(주석·alias·추가 dependency)이 날아간다.

### values 병합 순서

ApplicationSet 의 `helm.valueFiles` 순서 그대로다.

1. `values.yaml`
2. `<env>/values-<cluster>.yaml`

`external-dns` 처럼 클러스터별 값이 없는 addon 은 1번만 쓴다.

## env/<cluster>.yaml

- 파일 이름이 클러스터 이름이고, 안의 `cluster` 필드와 일치해야 한다 (`{{cluster}}` 로 치환됨).
- 클러스터별 Secrets Manager 경로는 템플릿의 `{{cluster}}`에서 만든다. 공통 `values.yaml`에 특정 클러스터의 경로를 기본값으로 두지 않는다.
- `env` 는 플랫폼(`eks`, `local`)이며 valueFiles 경로의 디렉토리(`{{env}}/values-{{cluster}}.yaml`)가 된다.
- `terraform-env-demo` 산출물(`vpcId`, `acm_arn`, `target_group.*`)은 손으로 넣지 말고
  `./scripts/update_env.sh` 로 갱신한다. 이미 값이 들어 있는 키만 교체하므로, 새 키는 먼저 추가해야 한다.
- `env` 를 바꾸면 렌더 출력 디렉토리도 함께 바뀐다. 옛 디렉토리에 남은 파일은 손으로 지운다.

## 플랫폼 공통 리소스 규칙

- 공통 `values.yaml`은 EKS 기본값이다. EKS의 명시적 env 설정과 기존 autoscaling 동작을 유지한다.
- EKS 렌더는 일반·init·테스트 컨테이너의 양수 CPU/memory requests와 memory limit을 요구한다.
  CPU limit은 필수가 아니다. Prometheus·Alertmanager operator 리소스의 예산도 검증한다.
- `local`은 전역 `resources.enabled: false`, `autoscaling.enabled: false`를 사용한다.
  Argo CD를 포함해 chart별로 같은 스위치를 중복 선언하지 않는다.
- 컨테이너·초기화 컨테이너·Job·operator가 만드는 Pod의 requests/limits를 제거한다.
  HPA·VPA·KEDA를 만들지 않으며 PVC의 storage 요청은 유지한다.
- 새 chart와 upstream 갱신도 `scripts/validate.py`의 렌더 결과 검사로 이 규칙을 확인한다.
- `core_tier: true`는 중요 addon을 terraform-env-demo `demo/6-eks-node/51-core-node-pool.tf`의 on-demand
  `core-2a`·`core-2c` 노드(label·taint `opspresso.com/tier=core`)에 둔다. 복제본이 하나뿐인 저장소인 LLDAP(계정)과
  Nexus(Runway 산출물)는 required affinity와 `karpenter.sh/do-not-disrupt`를 쓴다. Karpenter consolidation이
  Nexus를 옮기면 EBS 재연결과 기동 동안(약 2분) Runway publish와 machine target 배포가 실패한다. Dex·istiod·ingress gateway는 preferred affinity로 복제본을 core에 두며
  HPA 증가분과 rollout surge는 Spot으로 넘친다. core NodePool이 없는 클러스터에서는 켜지 않는다.

## addons/eks/<addon>.yaml

- `kind: ApplicationSet` + git files generator 로 `env/*.yaml` 을 읽어 클러스터별로 fan-out 한다.
- mgmt 클러스터 전용 addon 은 `env/eks-demo.yaml` 하나만 나열하고 `name` 에
  `# only management cluster` 주석을 단다.
- namespace 는 `addon-<name>`. upstream 관례가 강한 것만 예외(`istio-system`, `argocd`).
- 다른 저장소의 chart를 쓰는 ApplicationSet은 그 저장소의 namespace를 쓰고 그 저장소에서 검사한다. 지금은 `agent-ci`(argocd-env-projects
  `charts/ci`, namespace `agent-ci`·`agent-ci-docker`·`agent-ci-forge`·`agent-release`, AppProject `ci`)뿐이다. `scripts/validate.py`는 `source.repoURL`이 이 저장소가 아닌 대상을 건너뛴다.
- label `opspresso.com/group: addons`, `opspresso.com/cluster: {{cluster}}` 를 유지한다.
- 배포를 멈출 때는 파일을 지우지 말고 `backup/` 으로 옮긴다. 되살릴 때는 반대로 옮긴다.
- `syncPolicy.automated` 는 대부분 켜져 있다. EKS의 `argo-cd`도 자동 sync(prune·selfHeal)다.
  Argo CD 자체의 변경은 merge하면 바로 반영되고 복구 경로에 영향을 준다. 켜져 있는 addon 을 임의로 끄거나
  꺼져 있는 addon 을 임의로 켜지 않는다.

## 재생성 · 검증

```bash
./scripts/gen_values.py -p eks -r grafana   # EKS chart 렌더
./scripts/build.sh                   # 전체 chart 렌더
./scripts/validate.py                # helm template 로 전체 검증
./scripts/validate.py -r grafana     # 한 chart 만
python3 -m pip install -r requirements/dev.txt
python3 -m pytest -q          # scripts 및 설치 회귀 테스트
```

`tests/conftest.py`는 테스트 시작 전에 dependency가 없는 모든 chart에 `helm dependency update`를 실행한다.
`scripts/validate.py`가 받지 않는 미배포 chart도 깨끗한 checkout에서 렌더할 수 있다.

`scripts/build.sh`는 값만 생성하며 Git index·커밋·원격 저장소를 변경하지 않는다.
템플릿의 `{{ config_checksum }}`은 `gen_values.py`가 `CHECKSUM_SOURCES`에 적힌 chart별 원천의 SHA-256(정렬된 JSON)으로 바꾼다.
설정을 시작할 때만 읽는 Pod에 쓴다. 설정이 바뀌면 Pod annotation이 바뀌어 Argo CD sync가 Pod를 다시 시작한다.
- `argo-workflows`: helm으로 렌더한 controller ConfigMap data. controller는 `retentionPolicy`를 시작할 때만 읽는다.
  그래서 이 chart를 생성하려면 helm과 upstream chart 다운로드가 필요하다.
- `grafana`(`checksum/alerting`): `values.yaml`과 클러스터 values의 `grafana.alerting`. Grafana는 경보 규칙·contact point·정책을
  시작할 때만 읽고, chart의 `checksum/config`는 `secret:` 항목을 포함하지 않는다.
`tests/test_checksum_sources.py`가 두 hook의 생성 값이 최신인지, `tests/test_config_checksum.py`·`tests/test_grafana_alerting_rollout.py`가
각 원천이 바뀔 때만 값이 바뀌는지 검사한다.
`main` 에 push 하면 `.github/workflows/push.yml`이 생성 → Helm 검증 → 테스트을 실행한 뒤,
생성된 `charts/*/*/values-*.yaml`만 `nalbam-bot` 이름으로 커밋한다. 로컬에서 렌더해
함께 커밋하면 diff 로 결과를 검토할 수 있다.

`.github/workflows/validate.yml`은 같은 검사를 읽기 권한으로 수동 실행한다. Pull request는 CI를 시작하지 않으며, main push의 build가 생성 파일을 게시하기 전에 검사한다.
렌더한 뒤 검증하므로 PR 에 렌더 결과가 빠져 있어도 템플릿 변경분이 검사된다.
CLI의 기본 대상은 `addons/`다. main push·수동 validate CI는 `-d addons -d backup`으로 보관 chart도 검증한다.
`backup/`은 배포되지 않지만 다시 활성화할 때의 route·자원 계약을 유지한다.

`scripts/validate.py` 는 `helm dependency update` 로 upstream chart 를 내려받는다.
결과물(`charts/*/charts/`, `charts/*/Chart.lock`)은 `.gitignore` 처리되어 있다.

## README 버전 테이블

`<!--- BEGIN_VERSION --->` ~ `<!--- END_VERSION --->` 구간은 이 저장소의 `scripts/update_versions.py` 가
`config/versions.json` 을 기준으로 생성한다. 직접 고치면 다음 실행에서 덮어써진다.
`scripts/update_versions.py` 는 `Chart.yaml` 을 수정하지 않는 감시 도구다.
버전 업그레이드는 `scripts/update_charts.sh` 로 기록된 최신 버전을 `Chart.yaml` 에 반영한다.
쉘은 같은 upstream 저장소의 동일 버전 dependency 를 함께 갱신하고(다른 감시 항목이 추적하는 dependency 는 제외),
잠금·비활성 항목과 로컬 chart 가 없는 항목은 건너뛴다. `"wrapper": false` 항목(`aws-controllers` 의 `s3-chart`·`dynamodb-chart`)은
자기 dependency 줄만 갱신한다. `locked` 는 근거가 있을 때만 쓰고 근거·해제 조건을 README "잠금 항목" 에 적는다.

`.github/workflows/versions.yml` 이 매일 UTC 22:00에 이 스크립트를 돌려 갱신분을 `nalbam-bot`
이름으로 main 에 커밋한다. 조회 실패가 있으면 run 은 실패로 표시되지만 성공한 chart 의
갱신분은 그대로 커밋된다.

- `CURRENT` — `charts/<NAME>/Chart.yaml` 의 version. 비어 있으면 그 chart 가 아직 없다는 뜻
- `LATEST` — upstream 저장소의 최신 버전 (괄호는 app version)
- ✅ 최신 / 빈칸 업그레이드 가능 / 🔒 잠금 / ⚪ 비활성

표의 행 목록은 `config/versions.json` 의 감시 목록이지 배포 목록이 아니다 — chart 디렉토리가 없는 항목
(`vllm-stack`)도 들어 있고, 배포 여부는 알 수 없다. 배포 여부는 `addons/` 에 Application/ApplicationSet 이
있는지로 판단한다. 감시 목록의 key 가 chart 디렉토리 이름과 다르면 `path` 필드로 맞춘다
(`istiod` → `istio`).

`Chart.yaml` 버전을 올리면 다음 cron 에서 표에 반영된다. 즉시 맞추려면 수동으로 돌린다.
표와 `Chart.yaml` 이 다르면 `Chart.yaml` 이 기준이다.

```bash
cat config/repos.txt | xargs -I {} bash -c 'helm repo add {}'
helm repo update

./scripts/update_versions.py
```

`"type": "oci"` 항목은 `helm show chart` 로 조회하고, chart 메타데이터 version 이 아니라 받은 레지스트리 태그를 기록한다
(kro 는 메타데이터 `v0.10.0`, 태그 `0.10.0`). 로그인이 필요한 레지스트리는
`helm registry login` 을 해 둬야 한다. 로그인이 없으면 해당 chart 만 Failed 로 집계되고
나머지는 정상 진행된다. `raw` chart 만 쓰는 매니페스트 chart 는 `raw` 가 `opspresso/helm-charts` 의 고정 사본(0.2.5)이라 감시하지 않는다.

## argocd-env-apps 와 다른 점

같은 이름의 파일이 다른 의미를 가지므로 두 저장소를 오갈 때 주의한다.

| | argocd-env-addons (여기) | argocd-env-apps |
|---|---|---|
| 배포 단위 | addon | application |
| 템플릿 파일 | `values-template.yaml.j2` | 같음 |
| phase | 없음 | `values-<phase>.yaml`, `versions-<phase>.json` |
| `env/*.yaml` | `phase` 필드 없음 | `phase` 필드 있음 |
| valueFiles | `values.yaml` → `<env>/values-<cluster>.yaml` | 그 사이에 `values-<phase>.yaml` 이 들어감 |
| 렌더 출력 경로 | `charts/<addon>/<env>/` | 같음 |
| chart 버전 | upstream chart 버전을 그대로 | 자체 SemVer |
| 버전 배포 | 없음 (수동 chart 버전 변경) | `repository_dispatch` → `gitops.py`|

## 관련 저장소

- `terraform-env-demo` — EKS·VPC·ALB·IAM Role. `env/*.yaml` 에 들어가는 ARN 의 출처.
- `argocd-env-apps` — 애플리케이션 배포.
- `opspresso/helm-charts` — `gateway-api-crds` 등 자체 chart 의 저장소.
