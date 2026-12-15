// 招聘岗位字段与默认模板的共享定义。
import type { JobCustomField } from './types';

export interface JobFieldConfig {
  key: string;
  label: string;
  enabled: boolean;
  external: boolean;
  required: boolean;
  defaultValue: string;
}

export interface JobSettings {
  fields: JobFieldConfig[];
  customFields: JobCustomField[];
  template: Record<string, string>;
  levels: string[];
}

const field = (key: string, label: string, defaultValue = ''): JobFieldConfig => ({
  key,
  label,
  enabled: true,
  external: false,
  required: false,
  defaultValue,
});

export const BUILTIN_JOB_FIELDS: JobFieldConfig[] = [
  field('title', '职位名称'),
  field('company', '所属公司'),
  field('region', '职位地区'),
  field('department', '职位部门'),
  field('level', '岗位层级', 'P5'),
  field('headcount', '招聘人数', '1'),
  field('owner', '负责人'),
  field('tags', '职位标签'),
  field('educationMin', '最低学历', '本科'),
  field('educationMax', '最高学历', '硕士'),
  field('ageMin', '最低年龄', '22'),
  field('ageMax', '最高年龄', '40'),
  field('salaryMin', '最低月薪'),
  field('salaryMax', '最高月薪'),
  field('experienceMin', '最低经验年限', '3'),
  field('experienceMax', '最高经验年限', '5'),
  field('gender', '性别要求', '不限'),
  field('majors', '专业要求'),
  field('description', '职位描述'),
  field('explanation', '职位说明'),
  field('responsibilities', '岗位职责'),
  field('requirements', '任职要求'),
];

export const DEFAULT_JOB_SETTINGS: JobSettings = {
  fields: BUILTIN_JOB_FIELDS,
  customFields: [],
  template: Object.fromEntries(BUILTIN_JOB_FIELDS.map((item) => [item.key, item.defaultValue])),
  levels: ['P4', 'P5', 'P6', 'P7', 'P8'],
};

export function normalizeJobSettings(raw: Partial<JobSettings> | undefined): JobSettings {
  return {
    fields: BUILTIN_JOB_FIELDS.map((def) => {
      const saved = raw?.fields?.find((item) => item.key === def.key);
      return saved ? { ...def, ...saved } : def;
    }),
    customFields: raw?.customFields || [],
    template: { ...DEFAULT_JOB_SETTINGS.template, ...(raw?.template || {}) },
    levels: raw?.levels?.length ? raw.levels : DEFAULT_JOB_SETTINGS.levels,
  };
}
