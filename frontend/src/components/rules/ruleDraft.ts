import type { Schemas } from '@/api/client'

export type RuleField = Schemas['RuleField']
export type RuleMatchType = Schemas['RuleMatchType']

export const RULE_FIELD_LABELS: Record<RuleField, string> = {
  description: 'Concepto',
  counterparty: 'Ordenante / beneficiario',
}

export const MATCH_TYPE_LABELS: Record<RuleMatchType, string> = {
  contains: 'Contiene',
  exact: 'Es exactamente',
  regex: 'Expresión regular',
}

export interface RuleDraft {
  category_id: number | null
  pattern: string
  field: RuleField
  match_type: RuleMatchType
  priority: number
  is_active: boolean
}

export const EMPTY_RULE: RuleDraft = {
  category_id: null,
  pattern: '',
  field: 'description',
  match_type: 'contains',
  priority: 100,
  is_active: true,
}
