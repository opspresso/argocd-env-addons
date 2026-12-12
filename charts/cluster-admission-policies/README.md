# Cluster admission policies

클러스터 전체에 적용하는 ValidatingAdmissionPolicy를 설치합니다. `addons/eks/cluster-admission-policies.yaml`이 배포하며(namespace `addon-cluster-admission-policies`, policy는 cluster 범위),
AppProject `addons`가 모든 cluster resource를 허용하므로 AppProject는 바꾸지 않습니다.

## efs-csi-node-own-node

EFS CSI node DaemonSet(EKS addon `aws-efs-csi-driver`, terraform-env-demo `demo/5-eks`)의 ServiceAccount
`efs-csi-node-sa`를 제한합니다. 이 계정의 ClusterRole은 모든 Node를 patch할 수 있습니다. driver에 필요한 것은 자기 Node에서
시작 taint `efs.csi.aws.com/agent-not-ready`를 지우는 것뿐입니다. 이 권한이 노출되면 다른 Node의 label·taint를 바꿔 Pod를
공격자가 장악한 노드로 끌어올 수 있습니다.

driver v3.5.3이 Node에 쓰는 요청은 `pkg/driver/node.go`의 `removeNotReadyTaint` 하나입니다. `CSI_NODE_NAME`(Pod의
`spec.nodeName`) Node에 JSON patch(`test`와 `replace` `/spec/taints`)를 보내 이 taint만 뺍니다. 남는 taint가 없으면 `taints`를
`null`로 바꿉니다. taint가 없으면 요청을 보내지 않습니다.

policy는 `efs-csi-node-sa`의 Node UPDATE(PATCH 포함)에만 적용되며 `failurePolicy: Fail`입니다. 다음을 요구합니다.

- 요청한 Pod token의 node 이름(user extra `authentication.kubernetes.io/node-name`)과 대상 Node가 같습니다. Pod나 Node에 묶인
  token만 이 값을 가집니다(Pod에 묶인 token은 feature `ServiceAccountTokenPodNodeInfo`, eks-demo에서 켜져 있음). 이 값이 없는
  token(Secret token, Secret에 묶인 token)은 같은 메시지로 거부합니다.
- taint는 줄기만 하며, 지울 수 있는 taint는 `efs.csi.aws.com/agent-not-ready`뿐입니다.
- label·annotation·finalizer·owner reference를 바꾸지 않습니다. 없는 객체를 가리키는 owner reference는 garbage collector가
  Node를 지우게 합니다.
- `taints` 외의 spec 필드를 바꾸지 않습니다. 필드 이름을 나열하지 않고 spec 전체를 비교하므로 `unschedulable`(cordon)·
  `providerID`·`podCIDR`·`podCIDRs`·`externalID`·`configSource`와 이후 Kubernetes가 추가하는 필드(v1.37의 alpha
  `podPreemptionPolicy` 등)를 모두 막습니다.

### 동기화 후 확인

1. `kubectl -n kube-system get ds efs-csi-node`의 desired와 ready가 같습니다.
2. 10분 동안 `kubectl -n kube-system logs -l app=efs-csi-node -c efs-plugin`에 `Forbidden`이나 `denied request`가 없습니다.
3. policy의 type check 경고가 없습니다. `kubectl get validatingadmissionpolicies efs-csi-node-own-node -o jsonpath='{.status.typeChecking}'`의
   결과가 `{}`입니다. 필드 이름이 틀린 식은 여기에 경고로 나타납니다.
4. 자기 Node의 빈 patch는 통과하고, 다른 Node patch와 자기 Node의 spec 변경은 거부됩니다. `N`은 efs-csi-node Pod가 있는 node,
   `M`은 다른 node입니다. `failurePolicy: Fail`이므로 식의 실행 오류도 거부로 나타납니다. 첫 명령이 통과해야 모든 식이 실제 요청에서
   오류 없이 실행된 것입니다.

   ```bash
   kubectl patch node "$N" --type=json -p '[{"op":"test","path":"/metadata/name","value":"'"$N"'"}]' --dry-run=server \
     --as=system:serviceaccount:kube-system:efs-csi-node-sa --as-user-extra=authentication.kubernetes.io/node-name="$N"
   kubectl patch node "$M" --type=merge -p '{"metadata":{"labels":{"x":"y"}}}' --dry-run=server \
     --as=system:serviceaccount:kube-system:efs-csi-node-sa --as-user-extra=authentication.kubernetes.io/node-name="$N"
   kubectl patch node "$N" --type=merge -p '{"spec":{"unschedulable":true}}' --dry-run=server \
     --as=system:serviceaccount:kube-system:efs-csi-node-sa --as-user-extra=authentication.kubernetes.io/node-name="$N"
   ```

   기대 결과: 첫 명령은 `node/<N> patched (no change)`입니다. 둘째 명령은 `efs-csi-node-sa changes only the Node its Pod runs on.`,
   셋째 명령은 `efs-csi-node-sa changes no Node spec field but taints.`로 거부됩니다. `--as-user-extra`로 node 이름을 직접 넣으므로 이 확인은
   policy 식을 검증하며 Pod token의 내용은 검증하지 않습니다.

### 남은 확인

현재 어떤 NodePool도 시작 taint `efs.csi.aws.com/agent-not-ready`를 쓰지 않으므로 driver가 Node를 patch하는 경로는 운영에서
실행되지 않았습니다. NodePool에 이 taint를 startup taint로 추가하면, 그 taint에 의존하기 전에 새 노드에서 `efs-csi-node`가
taint를 지우는지 확인합니다.
