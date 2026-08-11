// 本地存储管理工具
// 管理任务 ID 列表的持久化

const TaskStorage = {
  KEY: '1688_task_list',

  // 获取所有任务 ID
  getAll() {
    const data = localStorage.getItem(this.KEY);
    return data ? JSON.parse(data) : [];
  },

  // 添加任务 ID
  add(taskId) {
    const tasks = this.getAll();
    if (!tasks.includes(taskId)) {
      tasks.unshift(taskId); // 新任务放前面
      localStorage.setItem(this.KEY, JSON.stringify(tasks));
    }
  },

  // 移除任务 ID
  remove(taskId) {
    const tasks = this.getAll().filter(id => id !== taskId);
    localStorage.setItem(this.KEY, JSON.stringify(tasks));
  },

  // 清空所有任务
  clear() {
    localStorage.removeItem(this.KEY);
  },
};

// 导出供全局使用
window.TaskStorage = TaskStorage;
