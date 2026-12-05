<script setup>
import { computed } from "vue";
defineOptions({ name: "MaterialValue" });
const props = defineProps({
  modelValue: null,
  field: { type: Object, default: () => ({}) },
  label: String,
});
const emit = defineEmits(["update:modelValue"]);
const options = computed(() =>
  (props.field.options || props.field.dataSource || [])
    .map((o) =>
      typeof o === "object" && o !== null ? o : { value: o, text: String(o) },
    )
    .filter((o) => "value" in o),
);
const multi = computed(
  () =>
    props.field.ui_type === "checkbox" ||
    props.field.uiType === "checkbox" ||
    props.field.multiple === true,
);
const object = computed(
  () =>
    props.modelValue &&
    typeof props.modelValue === "object" &&
    !Array.isArray(props.modelValue),
);
const labels = {
  value: "选项",
  text: "名称",
  unit: "单位",
  minOrderQuantity: "起订量",
  beginAmount: "起订量",
  freightId: "运费模板",
  addressId: "发货地址",
  weight: "重量",
  length: "长",
  width: "宽",
  height: "高",
  type: "方式",
  deliveryTime: "交货时间",
  days: "天数",
};
function checked(value) {
  return (Array.isArray(props.modelValue) ? props.modelValue : []).some(
    (v) => v === value,
  );
}
function toggle(value, enabled) {
  const values = Array.isArray(props.modelValue) ? [...props.modelValue] : [];
  emit(
    "update:modelValue",
    enabled
      ? [...values.filter((v) => v !== value), value]
      : values.filter((v) => v !== value),
  );
}
</script>
<template>
  <div class="material-value">
    <div v-if="multi && options.length" class="review-options">
      <label v-for="option in options" :key="JSON.stringify(option.value)"
        ><input
          type="checkbox"
          :checked="checked(option.value)"
          @change="toggle(option.value, $event.target.checked)"
        />{{ option.text }}</label
      >
    </div>
    <select
      v-else-if="options.length"
      :value="
        JSON.stringify(
          object && 'value' in modelValue ? modelValue.value : modelValue,
        )
      "
      @change="
        emit(
          'update:modelValue',
          $event.target.value ? JSON.parse($event.target.value) : null,
        )
      "
      :aria-label="label"
    >
      <option value="">请选择</option>
      <option
        v-for="option in options"
        :key="JSON.stringify(option.value)"
        :value="JSON.stringify(option.value)"
      >
        {{ option.text }}
      </option>
    </select>
    <div v-else-if="object" class="review-object">
      <label v-for="(value, key) in modelValue" :key="key"
        ><span>{{ labels[key] || key }}</span
        ><MaterialValue
          :model-value="value"
          :label="labels[key] || key"
          @update:model-value="
            emit('update:modelValue', { ...modelValue, [key]: $event })
          "
      /></label>
    </div>
    <label v-else-if="typeof modelValue === 'boolean'" class="review-check"
      ><input
        type="checkbox"
        :checked="modelValue"
        @change="emit('update:modelValue', $event.target.checked)"
      />启用</label
    >
    <input
      v-else-if="
        typeof modelValue === 'number' ||
        /number|amount|price/i.test(field.field_type || field.uiType || '')
      "
      type="number"
      :value="modelValue"
      :aria-label="label"
      @input="
        emit(
          'update:modelValue',
          $event.target.value === '' ? null : Number($event.target.value),
        )
      "
    />
    <input
      v-else
      :value="Array.isArray(modelValue) ? modelValue.join('、') : modelValue"
      :aria-label="label"
      @input="emit('update:modelValue', $event.target.value)"
    />
  </div>
</template>
