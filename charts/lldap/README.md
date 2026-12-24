# lldap

플랫폼 로그인의 사용자 디렉터리다. 플랫폼 Dex(`charts/dex`)의 connector `lldap`이
LDAP으로 사용자를 확인하고, LLDAP 그룹 이름을 claim `groups`로 넘긴다.
namespace는 `addon-lldap`, 웹 UI 주소는 `https://id.demo.opsp.dev`다.

공식 이미지 `lldap/lldap`(rootless)을 opspresso `app` chart로 배포한다. LLDAP은 Helm chart를 내지 않는다.

## 로그인 흐름

1. addon(Grafana, Keep, GitLab 등)과 Agent Studio가 플랫폼 Dex(`https://sso.demo.opsp.dev`)로 보낸다.
2. Dex의 로그인 폼에 LLDAP 사용자의 이메일·비밀번호를 넣는다. connector가 `lldap` 하나라 선택 화면은 없다.
   Dex 세션이 유효하면 폼 없이 바로 돌아간다(`charts/dex/README.md`).
3. Dex는 `uid=<admin>,ou=people,<base_dn>`으로 bind해 `mail`이 같은 사용자와 그룹을 찾는다.
   계정의 subject는 LLDAP 사용자 ID(`uid`)라 이메일을 바꿔도 각 서비스의 계정이 유지된다.
4. 그룹 `sre`는 관리자, `dev`는 일반 사용자다(`env/<cluster>.yaml`의 `sso`). 그룹이 없는 LLDAP 사용자도
   로그인할 수 있으며 읽기 권한만 받는다. Keep만 그룹이 없는 사용자를 거부한다.

## 관리자 계정

LLDAP 관리자는 Argo CD 관리자와 같은 값을 쓴다.

| 시크릿 | 용도 |
| --- | --- |
| `/k8s/common/admin-user` | LLDAP 관리자 아이디(웹 UI 로그인), Dex bind 사용자. Dex 로그인은 이메일 `lldap.admin_email` |
| `/k8s/common/admin-password` | LLDAP 관리자 비밀번호, Dex bind 비밀번호 |
| `/k8s/common/lldap/jwt-secret` | 웹 UI 세션 서명 키. 바꾸면 모든 세션이 끊긴다 |
| `/k8s/common/lldap/key-seed` | 비밀번호 저장 키의 seed. **바꾸면 모든 사용자 비밀번호가 맞지 않는다** |

- `lldap/*` 값은 `install/eks/secrets.sh`가 없을 때만 만든다.
- LLDAP은 시작할 때마다 관리자 비밀번호를 Secrets Manager 값으로 되돌린다(`LLDAP_FORCE_LDAP_USER_PASS_RESET=always`).
  웹 UI에서 관리자 비밀번호를 바꾸지 말고 Secrets Manager 값을 바꾼다.
- Secrets Manager 값을 바꾼 뒤에는 ExternalSecret `lldap-secret`(addon-lldap)과 `dex-secret`(addon-dex)이 새 값을 읽은 다음
  `lldap` Deployment와 `dex` Deployment를 재시작한다.

## 그룹과 사용자

- PostSync Job `lldap-bootstrap`이 sync마다 `lldap.admin_groups`·`lldap.member_groups`(`sre`, `dev`)를 만들고
  관리자를 `lldap_admin`과 `sre`에 넣는다. 아무것도 지우지 않는다.
- email은 관리자만 바꿀 수 있다. LLDAP v0.6.4에는 `mail`을 읽기 전용으로 만드는 설정이 없고, 사용자가 GraphQL
  `updateUser`로 자기 `mail`을 바꿀 수 있다. 그 값이 Dex의 email claim이 되고, Agent Studio는 이 email로 기존 계정을
  자동 연결한다(`OIDC_TRUST_EMAIL`). 그래서 일반 사용자가 LLDAP API에 닿지 못하게 막는다.
  - 웹 UI와 GraphQL API는 oauth2-proxy 뒤에 있다. `sso.admin_groups`(`sre`)만 열 수 있다(AuthorizationPolicy `lldap`).
  - NetworkPolicy는 API 포트 17170을 ingress gateway Pod와 이 namespace의 bootstrap Job에만 연다.
    LDAP 포트 3890은 Dex Pod에만 연다.
  - 관리자가 아닌 사용자를 `sre`에 넣으면 그 사용자도 email을 바꿀 수 있다.
- 사용자 추가·email 변경·그룹 배정·비밀번호 재설정은 관리자가 웹 UI에서 한다. 사용자는 비밀번호 변경을 관리자에게 요청한다.
- 로그인 ID가 email이다. 사용자를 만들 때 email을 넣는다. LLDAP은 email 중복을 허용하지 않는다.
- SMTP가 없어 비밀번호 재설정 메일은 보내지 않는다.
- GitLab CE 관리자는 그룹이 아니라 `gitlab.admins`의 로그인 이름으로 정한다.
  GitLab은 `admin`을 예약해 LLDAP 관리자를 `admin1`로 만든다. `sre`에 사용자를 넣으면 이 목록에도 추가한다.
- Grafana 로컬 관리자도 로그인 이름이 `admin`이다. LLDAP 관리자는 email로 이 계정에 연결된다. 두 email이 다르면
  Grafana 로그인이 `unable to create user`로 실패한다. Grafana가 이미 있으면 관리자 email을 `lldap.admin_email`로 바꾼다.

  ```bash
  # The Grafana image is distroless: it has no shell or curl. Run the port-forward in another terminal.
  # kubectl -n addon-grafana port-forward deploy/grafana 3000:3000
  key() { kubectl -n addon-grafana get secret grafana-secret -o jsonpath="{.data.$1}" | base64 -d; }
  curl -s -u "$(key admin-user):$(key admin-password)" -X PUT -H "Content-Type: application/json" \
    -d '{"email":"admin@nalbam.com","login":"admin"}' http://localhost:3000/api/users/1
  ```

## 저장소와 백업

- SQLite `/data/users.db`와 `/data/lldap_config.toml`이 PVC `lldap`(gp3 1Gi)에 있다. 설정은 환경 변수가 덮어쓴다.
- `lldap.base_dn`은 처음 시작한 뒤 바꾸지 않는다. 모든 DN이 바뀐다.
- 별도 백업은 없다. PVC를 잃으면 bootstrap이 그룹과 관리자를 다시 만들지만 다른 사용자는 다시 만들어야 한다.

## 네트워크

NetworkPolicy는 웹 UI(17170)를 `istio-system`과 같은 namespace에, LDAP(3890)을 `addon-dex`의 Dex Pod에만 연다.
LDAP은 클러스터 안에서 TLS 없이 쓴다.
