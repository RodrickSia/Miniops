{{/* Release-scoped names. */}}
{{- define "minibricks.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 50 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 50 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "minibricks.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Values.image.tag | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{/* Selector labels for one component: include with (dict "ctx" $ "component" "api"). */}}
{{- define "minibricks.selector" -}}
app.kubernetes.io/name: {{ .ctx.Chart.Name }}
app.kubernetes.io/instance: {{ .ctx.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{/* A MiniBricks image reference: include with (dict "ctx" $ "name" "api"). */}}
{{- define "minibricks.image" -}}
{{- printf "%s/%s:%s" .ctx.Values.image.registry .name .ctx.Values.image.tag -}}
{{- end -}}

{{- define "minibricks.apiService" -}}{{ include "minibricks.fullname" . }}-api{{- end -}}
{{- define "minibricks.uiService" -}}{{ include "minibricks.fullname" . }}-ui{{- end -}}
{{- define "minibricks.mlflowService" -}}{{ include "minibricks.fullname" . }}-mlflow{{- end -}}

{{/* host[:port] of publicUrl. */}}
{{- define "minibricks.publicHost" -}}
{{- $url := urlParse .Values.publicUrl -}}
{{- $url.host -}}
{{- end -}}

{{- define "minibricks.podDefaults" -}}
{{- with .Values.nodeSelector }}
nodeSelector:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- with .Values.tolerations }}
tolerations:
  {{- toYaml . | nindent 2 }}
{{- end }}
{{- end -}}
