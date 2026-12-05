import { ref } from "vue";
export const toast = ref(null);
let timer;
export function notify(message, error = false) {
  clearTimeout(timer);
  toast.value = { message, error };
  timer = setTimeout(() => {
    toast.value = null;
  }, 3500);
}
