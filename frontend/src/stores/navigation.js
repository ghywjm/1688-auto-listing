import { defineStore } from 'pinia';

export const useNavigationStore = defineStore('navigation', {
  state: () => ({
    currentRoute: '/tasks',
  }),
  actions: {
    setCurrentRoute(route) {
      this.currentRoute = route;
    },
  },
});
