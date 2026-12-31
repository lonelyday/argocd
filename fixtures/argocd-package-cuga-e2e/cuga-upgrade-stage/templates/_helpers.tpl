{{- define "cuga-upgrade-stage.stage" -}}
{{- required "stage must be precheck, upgrade or health" .Values.stage -}}
{{- end -}}

{{- define "cuga-upgrade-stage.name" -}}
tenant0-upgrade-cuga-{{ include "cuga-upgrade-stage.stage" . }}
{{- end -}}

{{- define "cuga-upgrade-stage.labels" -}}
app.kubernetes.io/name: tenant0-upgrade-cuga
app.kubernetes.io/component: {{ include "cuga-upgrade-stage.stage" . }}
app.kubernetes.io/part-of: tenant0-upgrade
{{- end -}}
