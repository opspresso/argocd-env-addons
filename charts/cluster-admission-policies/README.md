# Cluster admission policies

클러스터 전체에 적용하는 ValidatingAdmissionPolicy를 설치합니다. `addons/eks/cluster-admission-policies.yaml`이 배포하며(namespace `addon-cluster-admission-policies`, policy는 cluster 범위),
AppProject `addons`가 모든 cluster resource를 허용하므로 AppProject는 바꾸지 않습니다.

## efs-csi-node-own-node

EFS CSI node DaemonSet(EKS addon `aws-efs-csi-driver`, terraform-env-demo `demo/5-eks`)의 ServiceAccount
`efs-csi-node-sa`를 제한합니다. 이 계정의 ClusterRole은 모든 Node를 patch할 수 있습니다. driver에 필요한 것은 자기 Node에서
시작 taint `efs.csi.aws.com/agent-not-ready`를 지우는 것뿐입니다. 이 권한이 노출되면 다른 Node의 label·taint를 바꿔 Pod를
공격자가 장악한 노드로 끌어올 수 있습니다.

policy는 `efs-csi-node-sa`의 Node UPDATE(PATCH 포함)에만 적용되며 `failurePolicy: Fail`입니다. 다음을 요구합니다.

- 요청한 Pod token의 node 이름(user extra `authentication.kubernetes.io/node-name`)과 대상 Node가 같습니다. Pod에 묶인
  token만 이 값을 가집니다(feature `ServiceAccountTokenPodNodeInfo`, eks-demo에서 켜져 있음).
- taint는 줄기만 하며, 지울 수 있는 taint는 `efs.csi.aws.com/agent-not-ready`뿐입니다.
- label·annotation·finalizer·owner reference를 바꾸지 않습니다. 없는 객체를 가리키는 owner reference는 garbage collector가
  Node를 지우게 합니다.
- `unschedulable`·`providerID`·`podCIDRs`를 바꾸지 않습니다.

### 동기화 후 확인

1. `kubectl -n kube-system get ds efs-csi-node`의 desired와 ready가 같습니다.
2. 10분 동안 `kubectl -n kube-system logs -l app=efs-csi-node -c efs-plugin`에 `Forbidden`이나 `denied request`가 없습니다.
3. 다른 Node patch가 거부됩니다.

   ```bash
   kubectl patch node <다른 node> --type=merge -p '{"metadata":{"labels":{"x":"y"}}}' --dry-run=server \
     --as=system:serviceaccount:kube-system:efs-csi-node-sa \
     --as-user-extra=authentication.kubernetes.io/node-name=<efs-csi-node Pod의 node>
   ```

   기대 결과: `efs-csi-node-sa changes only the Node its Pod runs on.`

### 남은 확인

현재 어떤 NodePool도 시작 taint `efs.csi.aws.com/agent-not-ready`를 쓰지 않으므로 driver가 Node를 patch하는 경로는 운영에서
실행되지 않았습니다. NodePool에 이 taint를 startup taint로 추가하면, 그 taint에 의존하기 전에 새 노드에서 `efs-csi-node`가
taint를 지우는지 확인합니다.
