const params = new URLSearchParams(window.location.search);
let route = document.body.dataset.route;
if (route === "/workbench") {
  const taskId = params.get("task_id") || params.get("task");
  if (taskId) route = "/task/" + encodeURIComponent(taskId);
  params.delete("task_id");
  params.delete("task");
}
const query = params.toString();
window.location.replace(
  "/#" + route + (query ? "?" + query : "") + window.location.hash,
);
