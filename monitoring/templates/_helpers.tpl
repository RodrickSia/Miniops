{{- define "mbmon.labels" -}}
app.kubernetes.io/part-of: minibricks
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{/* Custom resources whose CRDs come with this same release: Argo CD skips the dry run until they exist. */}}
{{- define "mbmon.crAnnotations" -}}
argocd.argoproj.io/sync-options: SkipDryRunOnMissingResource=true
{{- end -}}
