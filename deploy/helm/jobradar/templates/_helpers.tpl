{{- define "jobradar.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "jobradar.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "jobradar.selector" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "jobradar.image" -}}
{{ .Values.image.repository }}:{{ .Values.image.tag | default .Chart.AppVersion }}
{{- end -}}

{{- define "jobradar.secretName" -}}
{{- if .Values.secrets.create -}}{{ include "jobradar.fullname" . }}-secrets{{- else -}}{{ .Values.secrets.existingSecret }}{{- end -}}
{{- end -}}

{{/* Environment shared by the api, worker and migration job. */}}
{{- define "jobradar.env" -}}
envFrom:
  - configMapRef:
      name: {{ include "jobradar.fullname" . }}-config
  - secretRef:
      name: {{ include "jobradar.secretName" . }}
{{- if .Values.postgresql.enabled }}
env:
  - name: POSTGRES_PASSWORD
    valueFrom:
      secretKeyRef:
        name: {{ include "jobradar.secretName" . }}
        key: POSTGRES_PASSWORD
  - name: JOBRADAR_DATABASE_URL
    value: "postgresql+asyncpg://{{ .Values.postgresql.user }}:$(POSTGRES_PASSWORD)@{{ include "jobradar.fullname" . }}-postgres:5432/{{ .Values.postgresql.database }}"
{{- end }}
{{- end -}}

{{/* Wait until the database answers (and, with migrated=true, is at the newest migration). */}}
{{- define "jobradar.waitForDb" -}}
- name: wait-for-db
  image: {{ include "jobradar.image" .root }}
  imagePullPolicy: {{ .root.Values.image.pullPolicy }}
  command: ["jobradar", "wait-for-db", "--timeout", "900"{{ if .migrated }}, "--migrated"{{ end }}]
  {{- include "jobradar.env" .root | nindent 2 }}
  securityContext: {{- toYaml .root.Values.securityContext | nindent 4 }}
  resources:
    requests: {cpu: 10m, memory: 64Mi}
    limits: {memory: 256Mi}
{{- end -}}
