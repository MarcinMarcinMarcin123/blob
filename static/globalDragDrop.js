const overlay = document.getElementById('drag-overlay')

let dragCounter = 0

document.addEventListener('dragenter', (e) => {
    e.preventDefault()

    dragCounter++

    overlay.classList.add('active')
})

document.addEventListener('dragover', (e) => {
    e.preventDefault()
})

document.addEventListener('dragleave', (e) => {
    dragCounter--

    if (dragCounter === 0) {
        overlay.classList.remove('active')
    }
})

document.addEventListener('drop', (e) => {
    e.preventDefault()

    overlay.classList.remove('active')

    dragCounter = 0

    const files = e.dataTransfer.files

    if (files.length > 0) {
        for (const file of files){
        uploadFile(file)}
    }
})

async function uploadFile(file) {
    

    const formData = new FormData()

    formData.append('file', file)

    try {
        const response = await fetch('/upload',{

            method: 'POST',
            body: formData

        })

        window.location.reload()

    } catch (error) {
        alert("Upload error!")
    }

}