const file = document.getElementById("file");
const drop = document.getElementById("drop");
const chosen = document.getElementById("chosen");
const show = () => {
	if (file.files.length) chosen.textContent = file.files[0].name;
};
file.addEventListener("change", show);
for (const type of ["dragenter", "dragover"])
	drop.addEventListener(type, (e) => {
		e.preventDefault();
		drop.classList.add("over");
	});
for (const type of ["dragleave", "drop"]) drop.addEventListener(type, () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => {
	e.preventDefault();
	if (e.dataTransfer.files.length) file.files = e.dataTransfer.files;
	show();
});
show();
