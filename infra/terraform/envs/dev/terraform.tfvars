# Dev settings, shared by local applies and CI (nothing in here is secret).
# From: terraform -chdir=../../bootstrap output
image_registry       = "607063196455.dkr.ecr.us-east-1.amazonaws.com/minibricks"
repo_url             = "git@github.com:RodrickSia/Miniops.git"
deploy_key_parameter = "/minibricks/argocd/repo-ssh-key"

# Everyone who runs terraform apply: the minibricks-admin IAM user and the CI apply role.
# The CI plan role reads the cluster.
cluster_admin_arns = [
  "arn:aws:iam::607063196455:user/minibricks-admin",
  "arn:aws:iam::607063196455:role/minibricks-github-apply",
]
cluster_viewer_arns = ["arn:aws:iam::607063196455:role/minibricks-github-plan"]

# Spot workers: about a third of the on-demand price, reclaimable with two minutes' notice (the node group
# drains a node and replaces it). Seven 2 vCPU / 8 GiB types, so Spot can fall back between them.
# Switch to "ON_DEMAND" before a demo where an interruption would hurt.
node_capacity_type  = "SPOT"
node_instance_types = ["t3.large", "t3a.large", "m6a.large", "m6i.large", "m5a.large", "m5.large", "m7i-flex.large"]
